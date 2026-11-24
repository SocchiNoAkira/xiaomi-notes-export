#!/usr/bin/env node
/**
 * browser-export.js — 从「小米云服务旧版网页」抓取解密后的笔记正文（E2EE 账号专用）。
 *
 * 背景：账号启用端到端加密（DOM 即 e2ee-*），API 返回正文为密文（16 字节头 + 高熵载荷），
 * 解密密钥经 keybag + 验证码换取、仅存于浏览器内，故只能读取浏览器已解密并渲染的内容。
 *
 * 会话策略（用户只输一次验证码）：
 *   1) 首次启动带 --remote-debugging-port=9222 的有头浏览器，抓完后**保持常驻**。
 *   2) 之后的每次运行优先 connectOverCDP 连接同一浏览器 → 不再触发设备验证。
 *   3) 只有浏览器真的被关闭后，才需要重新验证一次。
 *
 * 数据正确性：
 *   - 正文取 `.ProseMirror`（纯正文，不含标题；note-content 会把标题混进来）。
 *   - 标题取 title-textarea / origin-title；为空即**无标题笔记**，正文就是那一句话，
 *     不能把它当标题剥掉。
 *   - 按左侧栏文件夹分类：先在各文件夹视图收集笔记归属，再统一导出到 <out>/<文件夹>/。
 *
 * 用法：
 *   node browser-export.js --out <目录>            抓取（首次会打开浏览器；之后复用常驻会话）
 *   node browser-export.js --out <目录> --probe    只诊断第一条，不写文件
 */
"use strict";

const fs = require("fs");
const os = require("os");
const path = require("path");

const NOTE_URL = "https://i.mi.com/note/h5#/";
const CDP_URL = "http://127.0.0.1:9222";
const UNLOCK_WAIT_MS = 8 * 60 * 1000;
const SKIP_SIDEBAR = new Set(["私密笔记", "最近删除", "待办", "未完成", "已完成", "我的文件夹", "切换到旧版", "切换到新版"]);

function cacheDir() {
  const home = os.homedir();
  switch (process.platform) {
    case "darwin": return path.join(home, "Library", "Caches", "mi-note-cli");
    case "win32": return path.join(process.env.LOCALAPPDATA || path.join(home, "AppData", "Local"), "mi-note-cli", "cache");
    default: return path.join(process.env.XDG_CACHE_HOME || path.join(home, ".cache"), "mi-note-cli");
  }
}

function loadPlaywright() {
  const candidates = [];
  const npxRoot = path.join(os.homedir(), ".npm", "_npx");
  if (fs.existsSync(npxRoot)) for (const d of fs.readdirSync(npxRoot)) candidates.push(path.join(npxRoot, d, "node_modules", "playwright"));
  candidates.push("/opt/homebrew/lib/node_modules/playwright", "/usr/local/lib/node_modules/playwright");
  for (const dir of candidates) {
    try { if (fs.existsSync(path.join(dir, "package.json"))) return require(dir); } catch {}
  }
  throw new Error("未找到 playwright 模块，请先运行 npx -y mi-note-cli@0.4.0 --help");
}

function sanitize(name) {
  return String(name || "")
    .replace(/[<>:"/\\|?*\x00-\x1f]/g, "_")
    .replace(/\s+/g, " ")
    .replace(/^\.+/, "").replace(/[.\s]+$/, "").trim().slice(0, 100);
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** 连接常驻会话；没有才启动新浏览器（启动时带 CDP 端口，供后续复用） */
async function getContext(chromium) {
  try {
    const browser = await chromium.connectOverCDP(CDP_URL);
    const ctx = browser.contexts()[0];
    if (ctx) {
      const page = ctx.pages()[0] || (await ctx.newPage());
      return { ctx, page, browser, owned: false };
    }
  } catch {
    /* 端口未就绪 → 走自启动 */
  }
  const ctx = await chromium.launchPersistentContext(path.join(cacheDir(), "browser-data"), {
    headless: false,
    chromiumSandbox: true,
    ignoreDefaultArgs: ["--no-sandbox", "--enable-automation"],
    channel: "msedge",
    args: ["--remote-debugging-port=9222"],
  });
  const page = ctx.pages()[0] || (await ctx.newPage());
  await page.goto(NOTE_URL, { waitUntil: "domcontentloaded", timeout: 40000 }).catch(() => undefined);
  return { ctx, page, browser: null, owned: true };
}

async function ensureUnlocked(page) {
  const deadline = Date.now() + UNLOCK_WAIT_MS;
  while (Date.now() < deadline) {
    const st = await page.evaluate(() => ({
      text: document.body.innerText,
      captcha: !!document.querySelector(".e2ee-device-captcha, .e2ee-main"),
    })).catch(() => null);
    if (st && !st.captcha && !st.text.includes("设备验证码") && st.text.length > 200) return true;
    await sleep(3000);
  }
  return false;
}

async function toOldUI(page) {
  const sw = await page.evaluate(() => {
    const el = Array.from(document.querySelectorAll("*")).find(
      (e) => e.children.length === 0 && (e.textContent || "").trim() === "切换到旧版");
    if (el) { el.click(); return true; }
    return false;
  }).catch(() => false);
  if (sw) { console.log("↔ 已切到旧版"); await page.waitForTimeout(6000); }
}

/** 读详情面板：标题（可为空）+ 纯正文（ProseMirror 优先） */
async function readNote(page) {
  return page.evaluate(() => {
    const clean = (s) => (s || "").replace(/\u00a0/g, " ").trim();
    const listEl = document.querySelector('[class*="note-list"]');
    const inList = (e) => !!(listEl && listEl.contains(e));

    let title = "";
    for (const sel of ['[class*="title-textarea"]', '[class*="origin-title"]']) {
      const el = document.querySelector(sel);
      if (el && !inList(el)) { title = clean(el.value || el.innerText); if (title) break; }
    }

    const sels = [".ProseMirror", '[class*="editor-body"]', '[class*="note-content"]', '[class*="editor-editor"]'];
    const blocks = [];
    for (const sel of sels) {
      document.querySelectorAll(sel).forEach((e) => {
        if (inList(e)) return;
        const t = clean(e.innerText);
        if (t) blocks.push({ sel, cls: String(e.className || "").slice(0, 40), len: t.length, txt: t });
      });
    }
    if (!blocks.length) return { title, body: "", src: "none" };
    // ProseMirror 优先；否则取最长块，并剥掉与标题相同的首行
    const pm = blocks.find((b) => b.sel === ".ProseMirror");
    let body = (pm ? pm.txt : blocks.sort((a, b) => b.len - a.len)[0].txt) || "";
    if (!pm && title && body.startsWith(title)) body = clean(body.slice(title.length));
    return { title, body, src: pm ? "ProseMirror" : blocks[0].cls };
  });
}

/** 当前可见列表项的键（标题 + 时间），用于去重与归属判断 */
async function visibleItems(page) {
  return page.evaluate(() =>
    Array.from(document.querySelectorAll('[class*="note-item"]')).map((el, i) => {
      const t = el.querySelector('[class*="note-preview-title"]');
      const time = el.querySelector('[class*="note-modified-time"]');
      return {
        i,
        title: ((t && t.innerText) || (el.innerText || "").split("\n")[0] || "").trim(),
        time: ((time && time.innerText) || "").trim(),
      };
    }));
}

async function scrollList(page) {
  await page.evaluate(() => {
    const items = document.querySelectorAll('[class*="note-item"]');
    let el = items.length ? items[0].parentElement : null;
    while (el && el !== document.body && el.scrollHeight <= el.clientHeight + 5) el = el.parentElement;
    const t = el && el !== document.body ? el : document.scrollingElement || document.documentElement;
    t.scrollTop = t.scrollTop + Math.round(t.clientHeight * 0.7);
  }).catch(() => {});
  try { await page.mouse.move(300, 400); await page.mouse.wheel(0, 700); } catch {}
  await page.waitForTimeout(1400);
}

async function clickSidebar(page, label) {
  return page.evaluate((name) => {
    const el = Array.from(document.querySelectorAll('[class*="sidebar-item"]'))
      .find((e) => (e.innerText || "").trim() === name);
    if (el) { el.click(); return true; }
    return false;
  }, label).catch(() => false);
}

async function main() {
  const argv = process.argv.slice(2);
  const outIdx = argv.indexOf("--out");
  const outDir = path.resolve(outIdx >= 0 ? argv[outIdx + 1] : path.join(process.cwd(), "raw"));
  const probeOnly = argv.includes("--probe");

  const { chromium } = loadPlaywright();
  const { page, browser, owned } = await getContext(chromium);
  console.log(owned ? "🌐 已启动浏览器（常驻，验证一次即可）" : "🔗 已连接常驻浏览器会话（无需重新验证）");

  if (!(await ensureUnlocked(page))) {
    console.error("✗ 超时未完成设备验证，请重试");
    process.exit(1);
  }
  console.log("✅ 已解锁");
  await toOldUI(page);

  // ---- 1) 侧栏勘察（只读取，不点击）----
  // 注意：绝不能点「私密笔记」——会触发 onetime_forceLogin 把会话踢回登录页。
  // 「我的文件夹」在无文件夹账号下没有子项（本账号 folders=0），故不做文件夹映射。
  const labels = await page.evaluate(() =>
    Array.from(document.querySelectorAll('[class*="sidebar-item"]'))
      .map((e) => (e.innerText || "").trim()).filter(Boolean));
  console.log(`侧栏分区: ${labels.join(" / ")}`);
  const folders = labels.filter((l) => l && !SKIP_SIDEBAR.has(l) && l !== "全部笔记");
  if (folders.length > 0) {
    console.log(`⚠ 检测到额外分区 ${folders.join("、")}，本次仅导出「全部笔记」，不外点其它分区`);
  }

  // ---- 2) 统一从「全部笔记」抓取正文 ----
  const clicked = await clickSidebar(page, "全部笔记").catch(() => false);
  if (!clicked) console.log("⚠ 未找到「全部笔记」入口，按当前视图继续");
  await page.waitForTimeout(1800);

  // 回到列表顶部（上一次运行可能把列表滚到了底部）
  await page.evaluate(() => {
    const items = document.querySelectorAll('[class*="note-item"]');
    let el = items.length ? items[0].parentElement : null;
    while (el && el !== document.body && el.scrollHeight <= el.clientHeight + 5) el = el.parentElement;
    const t = el && el !== document.body ? el : document.scrollingElement || document.documentElement;
    t.scrollTop = 0;
  }).catch(() => {});
  await page.waitForTimeout(1500);

  const visited = new Set();
  const manifest = [];
  let saved = 0, failed = 0, noNew = 0, probeCount = 0;
  if (!probeOnly) fs.mkdirSync(outDir, { recursive: true });

  for (let round = 0; round < 20 && noNew < 3; round++) {
    const items = await visibleItems(page);
    let newInRound = 0;

    for (const it of items) {
      const key = `${it.title}|${it.time}`;
      if (visited.has(key)) continue;
      visited.add(key);
      newInRound++;

      try {
        await page.evaluate((n) => {
          const els = document.querySelectorAll('[class*="note-item"]');
          if (els[n]) els[n].click();
        }, it.i);
        await page.waitForTimeout(2000);
        const note = await readNote(page);

        const rawTitle = sanitize(note.title);            // 可能为空 = 无标题笔记
        const bodyText = (note.body || "").trim();
        const firstLine = sanitize(bodyText.split("\n").find((l) => l.trim()) || "");
        const baseName = rawTitle || firstLine || "未命名笔记";

        if (probeOnly) {
          probeCount++;
          console.log(`\n[探针 ${probeCount}] 标题: ${rawTitle || "(无标题)"}　节点: ${note.src}　正文 ${bodyText.length} 字`);
          console.log(`  正文前 300:\n${bodyText.slice(0, 300) || "（空）"}`);
          if (probeCount >= 4) process.exit(0);
          continue;
        }

        if (!bodyText && !rawTitle) { failed++; continue; }

        const folder = "未分类";
        const dir = outDir;
        fs.mkdirSync(dir, { recursive: true });

        let fileName = `${baseName}.md`;
        let n = 2;
        while (fs.existsSync(path.join(dir, fileName))) {
          fileName = `${baseName}_${n}.md`;
          n++;
        }
        // 无标题笔记：正文即那一句话，不要伪造标题
        const content = rawTitle ? `# ${rawTitle}\n\n${bodyText}\n` : `${bodyText || rawTitle}\n`;
        fs.writeFileSync(path.join(dir, fileName), content, "utf-8");
        saved++;
        console.log(`  ✓ [${folder}] ${fileName}（${bodyText.length} 字，${note.src}）`);
        manifest.push({ title: rawTitle || null, untitled: !rawTitle, folder, file: path.relative(outDir, path.join(dir, fileName)), chars: bodyText.length });
      } catch (e) {
        failed++;
        console.log(`  ${it.title} → 失败: ${String(e.message).split("\n")[0]}`);
      }
    }

    if (newInRound === 0) noNew++; else noNew = 0;
    await scrollList(page);
  }

  if (!probeOnly) {
    fs.writeFileSync(path.join(outDir, ".browser-export-manifest.json"),
      JSON.stringify({ generatedAt: new Date().toISOString(), saved, failed, folders: folders, notes: manifest }, null, 2), "utf-8");
    console.log(`\n=== 完成：保存 ${saved} 条，失败 ${failed} 条 → ${outDir} ===`);
  }

  if (owned) {
    console.log("\n🔒 浏览器保持常驻。之后的导出会直接连接这个会话，不再要求验证码。");
    console.log("   只有当你关闭浏览器后，下一次才需要重新验证。");
    await new Promise((resolve) => page.context().on("close", resolve));
  } else {
    // 复用会话：直接退出进程，绝不调用 browser.close()（可能连带关闭浏览器）
    console.log("\n（本次为复用会话，浏览器保持打开；进程退出仅断开调试连接）");
  }
  process.exit(saved > 0 || probeOnly ? 0 : 1);
}

main().catch((e) => { console.error("✗ " + (e && e.message ? e.message : String(e))); process.exit(1); });
