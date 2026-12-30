#!/usr/bin/env node
// Claude Code statusline — 全量指标版 + stringzhao.life/colors 色彩体系
// 色彩原则：品牌色 Sage 仅小面积点睛（套餐/健康态），模型名用 Sky(info)，大面积用 H=95 暖调灰阶承接层级，
//           语义色 Amber(warning)/Vermillion(error)。OKLCH 运行时转 truecolor。
// 设计：模型(·套餐身份簇) / 项目 / git(分支·脏净·增删行) / ctx(进度条+%+绝对值) / 订阅限额(5h·周/月，GLM/Kimi 按域名自动识别)
// 缓存：git 用 session_id+5s 缓存；订阅限额用 session_id+5min 缓存（含 provider 字段，切 provider 自动重取）；
//       套餐解析用独立 session_id+5min 缓存（与 quota 缓存解耦：quota 整体覆盖写，plan 字段并入会被静默清零）
// 自适应：按优先级裁剪（ctx 最高），窄终端切双行
import { execSync, execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { closeSync, existsSync, openSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { join } from 'node:path';
import { WriteStream } from 'node:tty';

// ===== 读 stdin JSON =====
const chunks = [];
for await (const buf of process.stdin) chunks.push(buf);
let d = {};
try { d = JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch {}

// ===== OKLCH → sRGB(truecolor) =====
// Ottosson Oklab 矩阵；色值用 OKLCH 定义，和 stringzhao.life/colors token 体系一致
function oklch(L, C, H) {
  const h = (H * Math.PI) / 180;
  const a = C * Math.cos(h), b = C * Math.sin(h);
  const l_ = L + 0.3963377774 * a + 0.2158037573 * b;
  const m_ = L - 0.1055613458 * a - 0.0638541728 * b;
  const s_ = L - 0.0894841775 * a - 1.2914855480 * b;
  const l = l_ ** 3, m = m_ ** 3, s = s_ ** 3;
  const r = +4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s;
  const g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s;
  const bl = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s;
  const enc = x => (x <= 0.0031308 ? 12.92 * x : 1.055 * Math.pow(x, 1 / 2.4) - 0.055);
  const cl = x => Math.max(0, Math.min(1, x));
  return [Math.round(cl(enc(r)) * 255), Math.round(cl(enc(g)) * 255), Math.round(cl(enc(bl)) * 255)];
}

// 色板（取自 stringzhao.life/colors 真实 CSS 值，暗色终端适配）
// H=95 暖调灰阶承接层级；品牌点睛用 Sage Light（页面 hover/选中态色，暗底清晰）；
// 语义色取页面真实色相（Amber H68 / Vermillion H23 / Sky H242），L 适度提亮保证暗底可读
const P = {
  ink:     oklch(0.90, 0.008, 95),    // 主文字：暖白（Ink 的暗底亮镜像）
  charcoal:oklch(0.68, 0.006, 95),    // 炭 — 次要文字
  smoke:   oklch(0.50, 0.005, 95),    // 烟 — dim 辅助 / 分隔符
  sage:    oklch(0.620, 0.075, 160),  // 苔浅 Sage Light #52A688 — 品牌点睛
  amber:   oklch(0.72, 0.150, 68),    // 琥 #D4920A — warning
  verm:    oklch(0.64, 0.170, 23),    // 朱 #D94F3D — error
  sky:     oklch(0.70, 0.115, 242),   // 天 #3B87CC — info
};
const R = '\x1b[0m';
const fg = ([r, g, b]) => `\x1b[38;2;${r};${g};${b}m`;
const c = (col, s) => `${col}${s}${R}`;          // col 为 fg() 输出
const pctCol = p => fg(p >= 80 ? P.verm : p >= 50 ? P.amber : P.sage);

// ===== 字段提取 =====
const model = d.model?.display_name || d.model?.id || '';
const ws = d.workspace || {};
const cwd = ws.current_dir || d.cwd || '';
const projectName = (ws.project_dir || cwd).split('/').filter(Boolean).pop() || '';
const cw = d.context_window || {};
const cost = d.cost || {};
const la = cost.total_lines_added || 0, lr = cost.total_lines_removed || 0; // 增删行，并入 git 段
const sid = d.session_id || d.conversation_id || 'nosession';
const sidShown = d.session_id || d.conversation_id || ''; // 上屏用：缺失整段隐藏（缓存键仍用 sid）
const pr = d.pr;
const wtName = d.worktree?.name || ws.git_worktree || '';

// ===== 上下文占用（官方：仅算输入 token，不含 output）=====
let ctxPct = (typeof cw.used_percentage === 'number') ? cw.used_percentage : null;
const ctxSize = cw.context_window_size || 0;
const ctxUsed = cw.total_input_tokens || 0; // 已含 cache_read + cache_creation（官方语义）
if (ctxPct === null && ctxSize && ctxUsed) ctxPct = (ctxUsed / ctxSize) * 100;
const hasCtx = ctxPct !== null && ctxPct >= 0;

// ===== git（session_id + 5s 缓存，避免高频刷新卡顿）=====
function gitInfo() {
  if (!cwd || !existsSync(cwd)) return null;
  const cf = join(tmpdir(), `cc-sl-${sid}.git`);
  try {
    if (Date.now() - statSync(cf).mtimeMs < 5000) return JSON.parse(readFileSync(cf, 'utf8'));
  } catch {}
  const q = JSON.stringify(cwd);
  let branch = '', dirty = 0;
  try {
    branch = execSync(`git -C ${q} --no-optional-locks rev-parse --abbrev-ref HEAD`,
      { encoding: 'utf8', stdio: ['pipe', 'pipe', 'ignore'] }).trim();
  } catch {}
  try {
    const out = execSync(`git -C ${q} --no-optional-locks status --porcelain`,
      { encoding: 'utf8', stdio: ['pipe', 'pipe', 'ignore'] });
    dirty = out.split('\n').filter(Boolean).length;
  } catch {}
  const info = { branch, dirty };
  try { writeFileSync(cf, JSON.stringify(info)); } catch {}
  return info;
}

// ===== 当前生效 env 两段式解析（进程 env → ~/.claude/settings.json 回落）=====
// quota 网络请求与套餐指纹解析共用（与 statusline-sage.sh 的 _read_glm_env 同源）
function getActiveEnv() {
  let token = process.env.ANTHROPIC_AUTH_TOKEN || '';
  let baseUrl = process.env.ANTHROPIC_BASE_URL || '';
  let model = process.env.ANTHROPIC_MODEL || '';
  if (!token || !baseUrl || !model) {
    // statusline 子进程不继承 settings.json 的 env 块：环境变量缺失时回落读 .env 字段
    try {
      const s = JSON.parse(readFileSync(join(homedir(), '.claude', 'settings.json'), 'utf8'));
      token = token || s.env?.ANTHROPIC_AUTH_TOKEN || '';
      baseUrl = baseUrl || s.env?.ANTHROPIC_BASE_URL || '';
      model = model || s.env?.ANTHROPIC_MODEL || '';
    } catch {}
  }
  return { token, baseUrl, model };
}

// ===== 订阅限额（GLM / Kimi 双 provider，按 ANTHROPIC_BASE_URL 域名自动识别）=====
// GLM:  GET {domain}/api/monitor/usage/quota/limit（裸 token）；TOKENS_LIMIT/CREDIT_LIMIT（订阅/资源包，
//       按账号计费类型二选一、字段同构）unit=3→5h / unit=6→周，直接给 percentage。
// Kimi: GET {domain}/coding/v1/usages（Bearer 前缀，裸 token 401）；
//       新套餐优先 usages.limit_5h / limit_month_total 的 used_ratio（5h + 月度共享总池）；
//       旧套餐回退 limits[] 300min→5h、顶层 usage→周；limit_month_code 仅为总池拆分，不单独展示。
// 认证复用 ANTHROPIC_AUTH_TOKEN；baseDomain 取自 ANTHROPIC_BASE_URL。
// 缓存带 provider 字段：同会话切 provider 后旧缓存直接作废重取；网络失败时退回过期缓存兜底。
function quota() {
  const { token, baseUrl } = getActiveEnv();
  if (!token || !baseUrl) return null;
  const m = baseUrl.match(/^(https?:\/\/[^/]+)/);
  if (!m) return null;
  const domain = m[1];
  const provider = /kimi\.com|moonshot/i.test(domain) ? 'kimi' : 'glm';
  const cf = join(tmpdir(), `cc-sl-${sid}.quota`);

  let old = null; // 过期缓存，网络失败时兜底
  try {
    const cached = JSON.parse(readFileSync(cf, 'utf8'));
    if (cached.provider === provider) {
      old = cached;
      if (Date.now() - statSync(cf).mtimeMs < 300000) return cached; // 5min 内直接用
    }
  } catch {}

  let body = '';
  try {
    body = provider === 'kimi'
      ? execSync(
          `curl -s --max-time 3 -H "Authorization: Bearer ${token}" -H "Accept: application/json" "${domain}/coding/v1/usages"`,
          { encoding: 'utf8', stdio: ['pipe', 'pipe', 'ignore'], timeout: 4000 }
        )
      : execSync(
          `curl -s --max-time 3 -H "Authorization: ${token}" -H "Content-Type: application/json" "${domain}/api/monitor/usage/quota/limit"`,
          { encoding: 'utf8', stdio: ['pipe', 'pipe', 'ignore'], timeout: 4000 }
        );
  } catch { return old; }

  const res = { provider };
  if (provider === 'kimi') {
    let j;
    try { j = JSON.parse(body); } catch { return old; }
    const pctOf = d => {
      if (!d) return undefined;
      const limit = Number(d.limit);
      const used = d.used !== undefined ? Number(d.used)
        : (d.remaining !== undefined ? limit - Number(d.remaining) : NaN);
      if (!Number.isFinite(used) || !Number.isFinite(limit) || limit <= 0) return undefined;
      return (used * 100) / limit;
    };
    const ratioPct = d => {
      if (!d || d.used_ratio === undefined || d.used_ratio === null || d.used_ratio === '') return undefined;
      const ratio = Number(d.used_ratio);
      return Number.isFinite(ratio) && ratio >= 0 ? ratio * 100 : undefined;
    };
    const w5 = (Array.isArray(j.limits) ? j.limits : []).find(l =>
      l?.window?.duration === 300 && /MINUTE/.test(l?.window?.timeUnit || ''));
    const p5 = ratioPct(j.usages?.limit_5h) ?? pctOf(w5?.detail);
    if (p5 !== undefined) res.h5 = p5;
    const pm = ratioPct(j.usages?.limit_month_total);
    if (pm !== undefined) res.month = pm;
    else {
      const pw = pctOf(j.usage);
      if (pw !== undefined) res.week = pw;
    }
  } else {
    let limits;
    try {
      const j = JSON.parse(body);
      limits = (j.data && j.data.limits) || j.limits || [];
    } catch { return old; }
    if (!Array.isArray(limits) || !limits.length) return old;
    for (const l of limits) {
      // 账号计费类型二选一：TOKENS_LIMIT（coding-plan 订阅）/ CREDIT_LIMIT（credit 资源包），
      // 字段同构（unit=3→5h、unit=6→周），两类都收（对齐 statusline-sage 的 _fetch_quota_sync）
      if (l.type !== 'TOKENS_LIMIT' && l.type !== 'CREDIT_LIMIT') continue;
      if (l.unit === 3) res.h5 = l.percentage;
      else if (l.unit === 6) res.week = l.percentage;
    }
  }
  if (res.h5 === undefined && res.week === undefined && res.month === undefined) return old;
  try { writeFileSync(cf, JSON.stringify(res)); } catch {}
  return res;
}

// ===== 套餐解析（cc-switch DB 只读消费）=====
// 用当前生效 token 的 sha256 前 8 位指纹匹配 ~/.cc-switch/cc-switch.db providers 表（仅 app_type='claude'），
// 紧贴 model 渲染身份簇「模型 · 套餐」。匹配链（与 statusline-sage.sh 同源）：
//   指纹唯一命中取之；撞车（同一把 key 配多个条目名）时 ① 条目 env.ANTHROPIC_MODEL 与当前 env 精确相等优先
//   ② is_current=1 优先 ③ sort_index 最小兜底（全同取查询序先到者，SQL 已 ORDER BY rowid）。
// fail-open：token 空 / DB 缺失 / schema 变更 / 损坏 / 无匹配 → 返回 ''（隐藏套餐段）；
//   DB 缺失时即使缓存仍新鲜也隐藏（fail-open 优先于缓存命中）。
// token 本体零输出零落盘：缓存只存 8 位指纹；缓存键 = {fp, active_model} 二元组，TTL 5min，按 session_id 隔离。
function resolvePlan() {
  try {
    const { token, model: am } = getActiveEnv();
    if (!token) return '';
    const fp = createHash('sha256').update(token).digest('hex').slice(0, 8);
    const db = join(homedir(), '.cc-switch', 'cc-switch.db');
    if (!existsSync(db)) return '';
    const cf = join(tmpdir(), `cc-sl-${sid}.plan`);
    try {
      const c = JSON.parse(readFileSync(cf, 'utf8'));
      if (c.fp === fp && c.am === am && Date.now() - statSync(cf).mtimeMs < 300000) return c.plan || '';
    } catch {}
    const sql = "SELECT name, is_current, sort_index, "
      + "CASE WHEN json_valid(settings_config) THEN json_extract(settings_config,'$.env.ANTHROPIC_AUTH_TOKEN') END, "
      + "CASE WHEN json_valid(settings_config) THEN json_extract(settings_config,'$.env.ANTHROPIC_MODEL') END "
      + "FROM providers WHERE app_type='claude' ORDER BY rowid;";
    let rows = '';
    try {
      rows = execFileSync('sqlite3', ['-readonly', '-separator', '\t', db, sql],
        { encoding: 'utf8', timeout: 3000, stdio: ['pipe', 'pipe', 'ignore'] });
    } catch { return ''; }
    let best = null;
    for (const line of rows.split('\n')) {
      if (!line) continue;
      const [name, cur, sidx, rtok, rmodel] = line.split('\t');
      if (!rtok) continue;
      const rfp = createHash('sha256').update(rtok).digest('hex').slice(0, 8);
      if (rfp !== fp) continue;
      const cand = {
        name,
        mm: rmodel && am && rmodel === am ? 1 : 0,
        mc: cur === '1' ? 1 : 0,
        si: /^\d+$/.test(sidx || '') ? parseInt(sidx, 10) : Infinity,
      };
      if (!best
        || cand.mm > best.mm
        || (cand.mm === best.mm && cand.mc > best.mc)
        || (cand.mm === best.mm && cand.mc === best.mc && cand.si < best.si)) best = cand;
    }
    const plan = best ? best.name : '';
    try { writeFileSync(cf, JSON.stringify({ fp, am, plan, ts: Date.now() })); } catch {}
    return plan;
  } catch { return ''; }
}

// ===== 组装 segments（group: id/m; pri 越大越不可被裁剪）=====
const vis = s => s.replace(/\x1b\[[0-9;]*m/g, '').length;
const seg = (text, group, pri) => ({ text, w: vis(text), group, pri });
const ids = [], mets = [];
const SEP = `${fg(P.smoke)} · ${R}`;

if (model) {
  // 身份簇：模型（天 Sky）· 套餐（苔浅 Sage 点睛）——「紧贴 model」的镜像形态（sage.sh 为 套餐·模型）；
  // plan 未命中 / 解析失败 → 仅模型（与旧行为一致）；stdin 缺模型字段 → 整簇不渲染
  const plan = resolvePlan();
  const cluster = c(fg(P.sky), model) + (plan ? SEP + c(fg(P.sage), plan) : '');
  ids.push(seg(cluster, 'id', 55));
}
if (projectName) ids.push(seg(c(fg(P.charcoal), projectName), 'id', 45));

// git 状态组：分支 · 脏净 · 增删行，整体维护在一起
const g = gitInfo();
if (g?.branch) {
  const parts = [c(fg(P.charcoal), '⎇ ' + g.branch)];
  parts.push(g.dirty === 0 ? c(fg(P.sage), '✓') : c(fg(P.amber), '●' + g.dirty));
  if (la || lr) parts.push(c(fg(P.smoke), `+${la}/-${lr}`));
  ids.push(seg(parts.join(' '), 'id', 85));
}
// worktree 名与分支名同源时（如分支 wt/<名>）不重复展示；仅补充信息时显示（detached HEAD / 名字不同源）
if (wtName && !(g?.branch && g.branch.includes(wtName))) ids.push(seg(c(fg(P.smoke), `(${wtName})`), 'id', 22));
if (pr?.number) {
  const pc = pr.review_state === 'approved' ? P.sage
    : pr.review_state === 'changes_requested' ? P.verm
    : pr.review_state === 'draft' ? P.smoke : P.amber;
  ids.push(seg(c(fg(pc), `#${pr.number}`), 'id', 25));
}
// 会话标识：行尾 sid <uuid>（pri 最低，窄终端最先被裁剪）；标签烟 Smoke、值苔浅 Sage，与 sage.sh 形态一致；
// 供 claude --resume <id> / agy --conversation <id> 复制使用
if (sidShown) ids.push(seg(`${c(fg(P.smoke), 'sid')} ${c(fg(P.sage), sidShown)}`, 'id', 10));

if (hasCtx) {
  const col = pctCol(ctxPct);  // <50% 苔绿 / 50-80% 琥 / >80% 朱
  const w = 10;
  const filled = Math.max(0, Math.min(w, Math.round(ctxPct / 100 * w)));
  const bar = '▓'.repeat(filled) + '░'.repeat(w - filled);
  mets.push(seg(`${col}${bar} ${Math.round(ctxPct)}%${R}`, 'm', 100));
}

// 订阅限额（5h · 周，GLM/Kimi 自动识别）：复用 pctCol 配色，与 ctx 进度条视觉统一
const q = quota();
if (q) {
  const parts = [];
  if (q.h5 !== undefined) parts.push(c(pctCol(q.h5), `5h ${Math.round(q.h5)}%`));
  if (q.month !== undefined) parts.push(c(pctCol(q.month), `月 ${Math.round(q.month)}%`));
  else if (q.week !== undefined) parts.push(c(pctCol(q.week), `周 ${Math.round(q.week)}%`));
  if (parts.length) mets.push(seg(parts.join(SEP), 'm', 75));
}

// ===== 输出（按优先级裁剪 + 窄终端双行降级）=====
const joinAll = arr => arr.map(x => x.text).join(SEP);
const totalW = arr => arr.reduce((s, x) => s + x.w, 0) + Math.max(0, arr.length - 1) * 3;
function trimPri(arr, maxW) {
  const a = arr.slice();
  while (a.length > 1 && totalW(a) > maxW) {
    let mi = 0;
    for (let i = 1; i < a.length; i++) if (a[i].pri < a[mi].pri) mi = i;
    a.splice(mi, 1);
  }
  return a;
}

// 终端宽度：COLUMNS（测试/显式覆盖）→ 控制终端 /dev/tty 实测（statusline 子进程的 stdout 是管道，
// 但与 CLI 共享控制终端；headless 无 tty 回落 120）。此前恒按 120 兜底，宽终端下高优段裁剪过度
function detectCols() {
  const envC = parseInt(process.env.COLUMNS || '', 10);
  if (Number.isFinite(envC) && envC > 0) return envC;
  try {
    const fd = openSync('/dev/tty', 'r+');
    try {
      const ws = new WriteStream(fd);
      const cc = ws.columns || 0;
      ws.destroy();
      if (cc > 0) return cc;
    } finally {
      try { closeSync(fd); } catch {}
    }
  } catch {}
  return 120;
}
const cols = detectCols();
const NARROW = 95;

const all = [...ids, ...mets];
let out;
if (totalW(all) <= cols) {
  out = joinAll(all);
} else {
  const single = trimPri(all, cols);
  if (cols >= NARROW) {
    out = joinAll(single);
  } else {
    const l1 = trimPri(ids, cols);
    const l2 = trimPri(mets, cols);
    out = (l1.length + l2.length >= single.length + 2)
      ? `${joinAll(l1)}\n${joinAll(l2)}`
      : joinAll(single);
  }
}
process.stdout.write(out);
