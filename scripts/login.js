#!/usr/bin/env node
/**
 * login.js — 用系统已安装的 Chrome / Edge 完成小米账号登录，并提供登录状态鉴权。
 *
 * 为什么需要它：上游 mi-note-cli 的 login 只认 Google Chrome（channel: "chrome"），
 * 找不到就回退到 Playwright 自带 Chromium（需另下 ~150MB）。只装 Edge 的机器两条路都断。
 *
 * 本脚本复用系统已装的 Chromium 系浏览器（Chrome → Edge），登录后把 cookie 写入
 * mi-note-cli 自己的缓存文件，上游 whoami / export 随后直接可用。零下载、零安装。
 *
 * 关键行为约定（v2，修正 v1 的两个缺陷）：
 *  1) **绝不主动关闭浏览器窗口**。窗口由用户自行关闭；本进程等待窗口关闭后退出。
 *     （v1 只要 serviceToken 可校验就 close()，会在二步验证尚未完成时抢关窗口。）
 *  2) **登录判定加严**：必须同时满足「页面已在 i.mi.com/note 且笔记列表已渲染」
 *     + 「cookie 可校验」，且连续成立 4 秒才确认；二步验证页地址不是 /note，
 *     因此不会被误判为已登录。
 *  3) 无总超时强杀；用户可随时 Ctrl+C。
 *
 * 用法：
 *   node login.js            交互式登录（打开系统浏览器；成功后窗口保留，你自己关）
 *   node login.js --status   登录状态鉴权：读缓存凭据并校验，不打开浏览器
 *   node login.js --check    仅检测可用浏览器，不打开浏览器
 *
 * 写入位置仅限上游缓存目录（macOS: ~/Library/Caches/mi-note-cli/）。
 */
"use strict";

const fs = require("fs");
const os = require("os");
const path = require("path");

const NOTE_URL = "https://i.mi.com/note/h5#/";
const NOTE_API_BASE = "https://i.mi.com/note/full/page/";
const POLL_INTERVAL = 2_000;
const CONFIRM_STABLE_MS = 4_000;
const POST_LOGIN_TRACK_MS = 300_000;
const VALIDATE_TIMEOUT = 10_000;
const CHROME_VERSION = "131";

/** 与上游 getCacheDir 保持一致的缓存目录 */
function cacheDir() {
  const home = os.homedir();
  switch (process.platform) {
    case "darwin":
      return path.join(home, "Library", "Caches", "mi-note-cli");
    case "win32":
      return path.join(process.env.LOCALAPPDATA || path.join(home, "AppData", "Local"), "mi-note-cli", "cache");
    default:
      return path.join(process.env.XDG_CACHE_HOME || path.join(home, ".cache"), "mi-note-cli");
  }
}

function cookieFile() {
  return path.join(cacheDir(), "cookie");
}

function browserDataDir() {
  return path.join(cacheDir(), "browser-data");
}

function systemBrowserPaths() {
  if (process.platform === "darwin") {
    return [
      { label: "Google Chrome", path: "/Applications/Google Chrome.app" },
      { label: "Microsoft Edge", path: "/Applications/Microsoft Edge.app" },
    ];
  }
  if (process.platform === "win32") {
    const base = process.env.PROGRAMFILES || "C:\\Program Files";
    const base86 = process.env["PROGRAMFILES(X86)"] || "C:\\Program Files (x86)";
    return [
      { label: "Google Chrome", path: path.join(base, "Google", "Chrome", "Application", "chrome.exe") },
      { label: "Microsoft Edge", path: path.join(base86, "Microsoft", "Edge", "Application", "msedge.exe") },
    ];
  }
  return [
    { label: "Google Chrome", path: "/usr/bin/google-chrome" },
    { label: "Microsoft Edge", path: "/usr/bin/microsoft-edge" },
  ];
}

function detectSystemBrowsers() {
  return systemBrowserPaths().filter((b) => fs.existsSync(b.path));
}

function loadPlaywright() {
  const candidates = [];
  const npxRoot = path.join(os.homedir(), ".npm", "_npx");
  if (fs.existsSync(npxRoot)) {
    for (const d of fs.readdirSync(npxRoot)) {
      candidates.push(path.join(npxRoot, d, "node_modules", "playwright"));
    }
  }
  const prefix = process.env.npm_config_prefix || "";
  if (prefix) candidates.push(path.join(prefix, "lib", "node_modules", "playwright"));
  candidates.push("/opt/homebrew/lib/node_modules/playwright");
  candidates.push("/usr/local/lib/node_modules/playwright");
  for (const dir of candidates) {
    try {
      if (fs.existsSync(path.join(dir, "package.json"))) return require(dir);
    } catch {
      /* 继续 */
    }
  }
  throw new Error(
    "未找到 playwright 模块。先运行一次以下命令生成依赖（不安装浏览器）：\n" +
      "  npx -y mi-note-cli@0.4.0 --help"
  );
}

function buildHeaders(cookie) {
  return {
    Cookie: cookie,
    Referer: "https://i.mi.com/note/h5",
    Origin: "https://i.mi.com",
    "User-Agent": `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/${CHROME_VERSION}.0.0.0 Safari/537.36`,
    Accept: "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "sec-ch-ua": `"Google Chrome";v="${CHROME_VERSION}", "Chromium";v="${CHROME_VERSION}", "Not_A Brand";v="24"`,
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"macOS"',
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
  };
}

function extractCookieValue(cookie, key) {
  const m = cookie.match(new RegExp(`(?:^|;\\s*)${key}=([^;]+)`));
  return m ? m[1] : "";
}

function maskUserId(id) {
  if (!id) return "(未知)";
  if (id.length <= 4) return id[0] + "***";
  return `${id.slice(0, 2)}***${id.slice(-2)}`;
}

async function extractCookies(context) {
  const cookies = await context.cookies("https://i.mi.com");
  return cookies.map((c) => `${c.name}=${c.value}`).join("; ");
}

async function validateCookie(cookie) {
  try {
    const resp = await fetch(`${NOTE_API_BASE}?ts=${Date.now()}&limit=1`, {
      headers: buildHeaders(cookie),
      signal: AbortSignal.timeout(VALIDATE_TIMEOUT),
    });
    if (!resp.ok) return false;
    const data = await resp.json();
    return data.result === "ok";
  } catch {
    return false;
  }
}

function readCachedCookie() {
  try {
    const s = fs.readFileSync(cookieFile(), "utf-8").trim();
    return s || null;
  } catch {
    return null;
  }
}

function saveCookie(cookie) {
  const dir = cacheDir();
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  try {
    fs.chmodSync(dir, 0o700);
  } catch {
    /* 非关键 */
  }
  const file = cookieFile();
  fs.writeFileSync(file, cookie, { encoding: "utf-8", mode: 0o600 });
  try {
    fs.chmodSync(file, 0o600);
  } catch {
    /* 非关键 */
  }
}

/** 页面是否已真正进入笔记页（二步验证页不满足，避免误判） */
async function isOnNotePage(page) {
  try {
    const info = await page.evaluate(() => {
      const hasList =
        !!document.querySelector(".note-list") ||
        !!document.querySelector('[class*="note"]') ||
        !!document.querySelector('[class*="list"]');
      return { href: location.href, hasList };
    });
    return info.href.includes("i.mi.com/note") && info.hasList;
  } catch {
    return false;
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function doStatus() {
  console.log(`缓存目录: ${cacheDir()}`);
  const cookie = readCachedCookie();
  if (!cookie) {
    console.log("✗ 未登录（无缓存凭据）");
    return 1;
  }
  const hasToken = /(?:^|;\s*)serviceToken=/.test(cookie);
  if (!hasToken) {
    console.log("✗ 缓存凭据不完整（缺 serviceToken），请重新登录：node scripts/login.js");
    return 1;
  }
  const ok = await validateCookie(cookie);
  if (!ok) {
    console.log("✗ 凭据已失效（API 校验失败），请重新登录：node scripts/login.js");
    return 1;
  }
  console.log(`✓ 登录态有效　账号: ${maskUserId(extractCookieValue(cookie, "userId"))}`);
  return 0;
}

async function main() {
  const args = new Set(process.argv.slice(2));

  if (args.has("--status")) {
    process.exit(await doStatus());
  }

  const found = detectSystemBrowsers();

  if (args.has("--check")) {
    if (found.length === 0) {
      console.log("✗ 未检测到 Chrome 或 Edge（登录需要其中之一）");
      process.exit(1);
    }
    console.log("✓ 可用于登录的浏览器：" + found.map((b) => b.label).join(" / "));
    process.exit(0);
  }

  if (found.length === 0) {
    console.error("✗ 未检测到 Google Chrome 或 Microsoft Edge。");
    console.error("  登录需要一个 Chromium 系浏览器；本脚本不会替你下载浏览器。");
    process.exit(1);
  }

  const { chromium } = loadPlaywright();
  const launchOptions = {
    headless: false,
    chromiumSandbox: true,
    ignoreDefaultArgs: ["--no-sandbox", "--enable-automation"],
  };

  let context = null;
  let usedLabel = "";
  const failures = [];
  for (const [channel, label] of [
    ["chrome", "Google Chrome"],
    ["msedge", "Microsoft Edge"],
  ]) {
    try {
      context = await chromium.launchPersistentContext(browserDataDir(), { ...launchOptions, channel });
      usedLabel = label;
      break;
    } catch (e) {
      failures.push(`${label}: ${String(e.message).split("\n")[0]}`);
    }
  }
  if (!context) {
    console.error("✗ Chrome 与 Edge 均无法启动。本脚本不下载任何浏览器，请检查安装是否完好：");
    for (const f of failures) console.error("  · " + f);
    process.exit(1);
  }

  console.log(`🌐 已用系统浏览器打开：${usedLabel}`);
  console.log("⏳ 请完成登录（如遇二步验证/短信验证码，请照常输入）。");
  console.log("   ⚠️ 窗口不会自动关闭；登录成功后请自行关闭窗口，本程序届时退出。\n");

  const page = context.pages()[0] || (await context.newPage());
  await page.goto(NOTE_URL).catch(() => undefined);

  let cookie = null;
  let stableSince = 0;
  let windowClosed = false;
  context.on("close", () => {
    windowClosed = true;
  });

  while (!cookie) {
    if (windowClosed) break;

    const onNotePage = await isOnNotePage(page);
    if (onNotePage) {
      const c = await extractCookies(context).catch(() => "");
      if (c && /(?:^|;\s*)serviceToken=/.test(c) && (await validateCookie(c))) {
        if (!stableSince) {
          stableSince = Date.now();
        } else if (Date.now() - stableSince >= CONFIRM_STABLE_MS) {
          cookie = c;
          break;
        }
      } else {
        stableSince = 0;
      }
    } else {
      stableSince = 0;
    }
    await sleep(POLL_INTERVAL);
  }

  if (cookie) {
    saveCookie(cookie);
    console.log("✅ 已确认登录，凭据已保存（权限 600）。");
    console.log(`   账号: ${maskUserId(extractCookieValue(cookie, "userId"))}`);
    console.log("   校验: node scripts/login.js --status");
    console.log("\n👉 若还有验证步骤（二步验证/短信）未完成，请在该窗口继续完成——");
    console.log("   凭据会自动跟踪更新。完成后关窗即可，程序最多再跟踪 5 分钟。\n");

    // 跟踪凭据变化，最多 5 分钟或直到窗口关闭（必须有界，否则浏览器进程滞留会导致无限等待）
    const trackUntil = Date.now() + POST_LOGIN_TRACK_MS;
    while (!windowClosed && Date.now() < trackUntil) {
      await sleep(POLL_INTERVAL);
      if (windowClosed) break;
      let pageCount = 0;
      try {
        pageCount = context.pages().length;
      } catch {
        break; // context 已关闭
      }
      if (pageCount === 0) break; // 窗口已关
      const c = await extractCookies(context).catch(() => "");
      if (c && c !== cookie && /(?:^|;\s*)serviceToken=/.test(c) && (await validateCookie(c))) {
        cookie = c;
        saveCookie(c);
        console.log("   ↻ 检测到凭据更新（验证已完成），已重新保存");
      }
    }

    console.log("\n完成。本程序退出；浏览器窗口若仍开着，可自行关闭。");
    process.exit(0);
  }

  console.error("\n✗ 窗口已关闭，未检测到完成登录，凭据未保存。");
  console.error("   如已登录但未识别，请重试：node scripts/login.js");
  process.exit(1);
}

main().catch((e) => {
  console.error("✗ " + (e && e.message ? e.message : String(e)));
  process.exit(1);
});
