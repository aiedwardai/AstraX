// 终端风 SPA：hash 路由 + 9 页视图，全部接入 /api 真数据。
import { api, subscribeEvents, type ApiResponse } from './api';

type Dict = Record<string, any>;

interface Context { projectId: string | null; navigate: (path: string) => void; }
interface Route {
  path: string;
  title: string;
  render: (el: HTMLElement, ctx: Context) => Promise<void>;
}

const app = document.getElementById('app') as HTMLElement;
let sseStop: (() => void) | null = null;
let refreshTimer: number | undefined;

// ---------- 通用工具 ----------
function esc(v: unknown): string {
  return String(v ?? '').replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c] as string);
}
function fmtTime(v: unknown): string {
  if (!v) return '-';
  const s = String(v);
  return s.length > 16 ? s.slice(0, 16).replace('T', ' ') : s;
}
function badge(v: unknown): string {
  const s = String(v ?? '-').toLowerCase();
  const cls = ['pass', 'done', 'ok', 'true'].includes(s) ? 'ok'
    : ['fail', 'error', 'failed', 'false'].includes(s) ? 'err'
    : ['partial', 'pending', 'running', 'warn'].includes(s) ? 'warn' : '';
  return `<span class="badge ${cls}">${esc(v ?? '-')}</span>`;
}
function link(href: string, text: unknown): string {
  return `<a href="${esc(href)}">${esc(text)}</a>`;
}
function table(head: string[], rows: string[][]): string {
  if (!rows.length) return `<p class="muted">暂无数据</p>`;
  return `<table class="tbl"><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join('')}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
}
function card(title: string, body: string, extraClass = ''): string {
  return `<div class="card ${extraClass}"><h3>${esc(title)}</h3>${body}</div>`;
}
function errorCard(msg: string): string {
  return card('请求失败', `<p class="err-text">${esc(msg)}</p><p class="muted">请确认后端 :9011 已启动，数据目录可写。</p>`);
}
function errOf(res: ApiResponse<unknown>): string {
  return res.error ? `${res.error.code}: ${res.error.message}` : '未知错误';
}
function toast(msg: string, kind: 'ok' | 'err' = 'ok'): void {
  const slot = document.getElementById('toast-slot');
  if (!slot) return;
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.textContent = msg;
  slot.appendChild(el);
  window.setTimeout(() => el.remove(), 4000);
}
function confirmToken(action: string): string | null {
  const v = window.prompt(`高风险操作：${action}\n请输入 CONFIRM 以继续：`);
  return v === 'CONFIRM' ? v : null;
}

function shell(title: string, body: string, active = ''): string {
  const nav: [string, string][] = [
    ['/', '总览'], ['/projects', '项目列表'], ['/assets', '资产库'],
    ['/outputs', '成片库'], ['/ops', '系统运维'], ['/settings', '系统设置'],
  ];
  return `
    <aside class="sidebar">
      <div class="brand">AIVidFactory<span>admin · terminal</span></div>
      <nav>${nav.map(([p, t]) => `<a href="#${p}" class="${active === p ? 'active' : ''}">${t}</a>`).join('')}</nav>
      <div class="sse-status" id="sse-status"><i></i><span>SSE 连接中</span></div>
    </aside>
    <main class="content"><h1>${esc(title)}</h1><div id="toast-slot"></div>${body}</main>`;
}

// ---------- SSE：全局单连接，事件触发当前页节流刷新 ----------
function setSse(on: boolean): void {
  const el = document.getElementById('sse-status');
  if (!el) return;
  el.classList.toggle('online', on);
  const span = el.querySelector('span');
  if (span) span.textContent = on ? 'SSE 已连接' : 'SSE 重连中';
}
function scheduleRefresh(): void {
  if (refreshTimer !== undefined) return;
  refreshTimer = window.setTimeout(() => { refreshTimer = undefined; void render(); }, 1500);
}
function ensureSse(): void {
  if (sseStop) return;
  sseStop = subscribeEvents(null, {
    onEvent() {
      setSse(true);
      const h = location.hash;
      if (h.includes('/queue') || h === '#/ops' || h === '#/' || h.includes('/projects/')) scheduleRefresh();
    },
    onStatus: setSse,
  });
}

// ---------- 路由 ----------
const ctx: Context = {
  projectId: null,
  navigate: (p: string) => { location.hash = p; },
};

const routes: Route[] = [
  { path: '#/', title: '总览', render: renderDashboard },
  { path: '#/projects', title: '项目列表', render: renderProjects },
  { path: '#/projects/:id', title: '项目详情', render: renderProjectDetail },
  { path: '#/projects/:id/config', title: '配置模板台', render: renderConfig },
  { path: '#/projects/:id/queue', title: '渲染队列', render: renderQueue },
  { path: '#/assets', title: '资产库', render: renderAssets },
  { path: '#/outputs', title: '成片库', render: renderOutputs },
  { path: '#/ops', title: '系统运维', render: renderOps },
  { path: '#/settings', title: '系统设置', render: renderSettings },
];

function matchRoute(hash: string): { route: Route; projectId: string | null } {
  const clean = hash || '#/';
  const explicit = routes.find((r) => r.path === clean);
  if (explicit) return { route: explicit, projectId: null };
  const parts = clean.split('/');
  if (parts[1] === 'projects' && parts[2]) {
    if (parts[3] === 'config') return { route: routes[3], projectId: parts[2] };
    if (parts[3] === 'queue') return { route: routes[4], projectId: parts[2] };
    return { route: routes[2], projectId: parts[2] };
  }
  return { route: routes[0], projectId: null };
}

async function render(): Promise<void> {
  ensureSse();
  const { route, projectId } = matchRoute(location.hash);
  ctx.projectId = projectId;
  try {
    await route.render(app, ctx);
  } catch (e) {
    app.innerHTML = shell(route.title, errorCard(e instanceof Error ? e.message : String(e)));
  }
}

// ---------- 1 总览 ----------
async function renderDashboard(el: HTMLElement): Promise<void> {
  const [p, h, r, o] = await Promise.all([
    api<Dict>('/projects?page=1&page_size=100'),
    api<Dict[]>('/ops/health'),
    api<Dict>('/ops/resources'),
    api<Dict[]>('/outputs'),
  ]);
  const projects: Dict[] = p.ok ? (p.data?.items ?? []) : [];
  const health = h.ok ? (h.data ?? []) : [];
  const res = r.ok ? r.data : null;
  const outputs = o.ok ? (o.data ?? []) : [];
  const pass = health.filter((x) => x.status === 'PASS').length;
  const stages = [1, 2, 3, 4].map((s) => `${s}:${projects.filter((x) => x.stage === s).length}`).join('  ');
  el.innerHTML = shell('总览', `
    <div class="grid">
      ${card('项目总数', `<div class="stat">${projects.length}</div><p class="muted">阶段分布 ${esc(stages)}</p>`)}
      ${card('服务健康', `<div class="stat">${pass}/${health.length || 6}</div><p class="muted">PASS 数 · 6 服务探测</p>`)}
      ${card('成片数', `<div class="stat">${outputs.length}</div><p class="muted">已归档 ${outputs.filter((x) => x.archived).length}</p>`)}
      ${card('资源水位', `<div class="stat ${res && !res.baseline_ok ? 'warn' : ''}">${res ? res.available_gb + ' GB' : '-'}</div><p class="muted">可用内存 · 磁盘 ${res ? res.disk_free_gb + ' GB' : '-'}</p>`)}
    </div>
    <div class="card" style="margin-top:14px"><h3>最近项目</h3>
      ${table(['名称', '模具', '阶段', '镜头', '更新时间'], projects.slice(0, 8).map((x) => [
        link(`#/projects/${x.id}`, x.name), esc(x.mold), `${x.stage} ${esc(x.stage_label ?? '')}`,
        `${x.done ?? 0}/${x.total ?? 0}`, esc(fmtTime(x.updated_at)),
      ]))}
    </div>
    <div class="card" style="margin-top:14px"><h3>服务明细</h3>
      ${table(['服务', '状态', '说明'], health.map((x) => [esc(x.name), badge(x.status), esc(x.detail)]))}
    </div>`, '/');
}

// ---------- 2 项目列表 ----------
async function renderProjects(el: HTMLElement): Promise<void> {
  const res = await api<Dict>('/projects?page=1&page_size=100');
  if (!res.ok) { el.innerHTML = shell('项目列表', errorCard(errOf(res)), '/projects'); return; }
  const items: Dict[] = res.data?.items ?? [];
  el.innerHTML = shell('项目列表', `
    ${card('新建项目', `<form id="new-project" class="form">
      <label>名称<input name="name" required placeholder="例如：夏夜萤火虫"></label>
      <label>模具<select name="mold"><option value="kids">kids</option><option value="science">science</option><option value="drama">drama</option></select></label>
      <label class="wide">故事梗概<textarea name="story_text" rows="2" required placeholder="一句话故事..."></textarea></label>
      <button class="btn primary" type="submit">创建（调用 LLM 生成剧本）</button>
    </form>`)}
    <div class="card" style="margin-top:14px"><h3>项目清单 · ${res.data?.total ?? 0}</h3>
      ${table(['名称', '模具', '阶段', '镜头', '更新', '操作'], items.map((x) => [
        link(`#/projects/${x.id}`, x.name), esc(x.mold), `${x.stage} ${esc(x.stage_label ?? '')}`,
        `${x.done ?? 0}/${x.total ?? 0}`, esc(fmtTime(x.updated_at)),
        `<button class="btn sm danger" data-action="soft-delete" data-id="${esc(x.id)}">软删</button>`,
      ]))}
    </div>`, '/projects');
  const form = el.querySelector<HTMLFormElement>('#new-project');
  form?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(form);
    const r = await api<Dict>('/projects', {
      method: 'POST',
      body: JSON.stringify({ name: fd.get('name'), mold: fd.get('mold'), story_text: fd.get('story_text') }),
    });
    if (r.ok && r.data?.id) { toast('项目已创建，剧本已生成'); ctx.navigate(`#/projects/${r.data.id}`); }
    else toast(`创建失败：${errOf(r)}`, 'err');
  });
}

const STAGE_NAMES: Record<number, string> = { 1: '剧本', 2: '资产', 3: '渲染', 4: '成片' };

// ---------- 3 项目详情 ----------
async function renderProjectDetail(el: HTMLElement, c: Context): Promise<void> {
  const pid = c.projectId ?? '';
  const [p, s] = await Promise.all([
    api<Dict>(`/projects/${pid}`),
    api<Dict[]>(`/projects/${pid}/snapshots`),
  ]);
  if (!p.ok) { el.innerHTML = shell('项目详情', errorCard(errOf(p)), '/projects'); return; }
  const d = p.data!;
  const steps = [1, 2, 3, 4].map((n) => {
    const skipped = d.mold === 'science' && n === 2;
    const cls = skipped ? 'skip' : d.stage > n ? 'done' : d.stage === n ? 'current' : '';
    return `<div class="step ${cls}"><b>${n}</b><span>${STAGE_NAMES[n]}${skipped ? '（跳过）' : ''}</span></div>`;
  }).join('');
  const snaps = s.ok ? (s.data ?? []) : [];
  el.innerHTML = shell('项目详情', `
    <div class="card"><h3>${esc(d.name)} · ${esc(d.mold)}</h3>
      <div class="steps">${steps}</div>
      <p class="muted">当前阶段：${d.stage} ${esc(d.stage_label ?? '')} · 门禁：${esc(d.stage_gate_result ?? '未校验')} · 快照：v${d.current_snapshot_version ?? '-'}</p>
      <div class="row">
        <a class="btn" href="#/projects/${esc(pid)}/config">配置模板台</a>
        <a class="btn" href="#/projects/${esc(pid)}/queue">渲染队列</a>
      </div>
    </div>
    ${card('镜头概览', table(['ID', '状态', '帧数', '输出', '错误'],
      (d.shots ?? []).map((sh: Dict) => [
        esc(sh.id), badge(sh.status), esc(sh.frames), esc(sh.output ?? '-'),
        esc(sh.last_error ?? '-'),
      ])))}
    ${card('配置快照', table(['版本', '备注', '哈希', '被引用', '时间'], snaps.map((x) => [
      'v' + x.version, esc(x.note), esc(String(x.content_hash).slice(0, 12)),
      badge(x.referenced_by_output ? 'yes' : 'no'), esc(fmtTime(x.created_at)),
    ])))}`, '/projects');
}

// ---------- 4 配置模板台 ----------
function readConfig(el: HTMLElement): Dict {
  const f = el.querySelector<HTMLFormElement>('#config-form');
  if (!f) return {};
  const fd = new FormData(f);
  return {
    narration: fd.get('narration') ?? '',
    voice_id: fd.get('voice_id') ?? 'Vivian',
    colors: { primary: fd.get('primary') ?? '' },
    bgm: fd.get('bgm') ?? '',
    hold_frames: Number(fd.get('hold_frames') ?? 0),
    loudness_lufs: Number(fd.get('loudness_lufs') ?? -16),
  };
}

async function renderConfig(el: HTMLElement, c: Context): Promise<void> {
  const pid = c.projectId ?? '';
  const [s, q] = await Promise.all([
    api<Dict[]>(`/projects/${pid}/snapshots`),
    api<Dict>(`/projects/${pid}/queue`),
  ]);
  const snaps = s.ok ? (s.data ?? []) : [];
  const shots = q.ok ? (q.data?.shots ?? []) : [];
  el.innerHTML = shell('配置模板台', `
    ${card('配置表单', `<form id="config-form" class="form">
      <label class="wide">旁白文本<textarea name="narration" rows="2" placeholder="输入旁白..."></textarea></label>
      <label>音色<input name="voice_id" value="Vivian"></label>
      <label>主色<input name="primary" value="#39d98a"></label>
      <label>BGM<input name="bgm" placeholder="bgm 路径"></label>
      <label>停留帧<input name="hold_frames" type="number" value="0"></label>
      <label>响度 LUFS<input name="loudness_lufs" type="number" step="0.1" value="-16"></label>
      <div class="row">
        <button class="btn" type="button" data-action="config-preview" data-pid="${esc(pid)}">预览缓存键</button>
        <button class="btn" type="button" data-action="trial-render" data-pid="${esc(pid)}" data-sid="${esc(shots[0]?.id ?? 'shot_01')}">试渲染首镜</button>
      </div>
    </form><div id="config-result" class="result"></div>`)}
    ${card('保存快照', `<form id="snapshot-form" class="form">
      <label class="wide">备注<input name="note" placeholder="例如：调整旁白与配色"></label>
      <button class="btn primary" type="button" data-action="snapshot-save" data-pid="${esc(pid)}">保存不可变快照</button>
    </form>`)}
    ${card('快照对比与回滚', `
      <div class="row">
        <label>从<select id="diff-from">${snaps.map((x) => `<option value="${x.version}">v${x.version}</option>`).join('')}</select></label>
        <label>到<select id="diff-to">${snaps.map((x) => `<option value="${x.version}">v${x.version}</option>`).join('')}</select></label>
        <button class="btn" type="button" data-action="snapshot-diff" data-pid="${esc(pid)}">对比</button>
      </div>
      <div id="diff-result" class="result"></div>
      <div class="row">${snaps.map((x) => `<button class="btn sm danger" data-action="snapshot-rollback" data-pid="${esc(pid)}" data-v="${x.version}">回滚 v${x.version}</button>`).join('')}</div>
      ${snaps.length ? '' : '<p class="muted">尚无快照，先保存一版。</p>'}`)}`, '/projects');
}

// ---------- 5 渲染队列 ----------
async function renderQueue(el: HTMLElement, c: Context): Promise<void> {
  const pid = c.projectId ?? '';
  const res = await api<Dict>(`/projects/${pid}/queue`);
  if (!res.ok) { el.innerHTML = shell('渲染队列', errorCard(errOf(res)), '/projects'); return; }
  const d = res.data!;
  const shots: Dict[] = d.shots ?? [];
  el.innerHTML = shell('渲染队列', `
    ${card('队列控制', `<p class="muted">并发恒为 1 · 串行执行 · 未清场不得启动</p>
      <div class="row">
        <button class="btn primary" data-action="queue-start" data-pid="${esc(pid)}">启动队列</button>
        <button class="btn" data-action="queue-pause" data-pid="${esc(pid)}" data-act="pause">暂停</button>
        <button class="btn" data-action="queue-pause" data-pid="${esc(pid)}" data-act="resume">恢复</button>
      </div>
      <p class="muted">${esc(JSON.stringify(d.summary ?? {}))}</p>`)}
    ${card('镜头列表', table(['ID', '状态', '帧数', '输出', '错误', '操作'], shots.map((sh) => [
      esc(sh.id), badge(sh.status), esc(sh.frames), esc(sh.output ?? '-'), esc(sh.last_error ?? '-'),
      `<button class="btn sm" data-action="shot-rerun" data-pid="${esc(pid)}" data-sid="${esc(sh.id)}">试重跑</button>
       <button class="btn sm danger" data-action="shot-reset" data-pid="${esc(pid)}" data-sid="${esc(sh.id)}">重置</button>`,
    ])))}`, '/projects');
}

// ---------- 6 资产库 ----------
async function renderAssets(el: HTMLElement): Promise<void> {
  const [w, p] = await Promise.all([
    api<Dict>('/ops/weights'),
    api<Dict>('/projects?page=1&page_size=100'),
  ]);
  const proj: Dict[] = p.ok ? (p.data?.items ?? []) : [];
  const molds = ['kids', 'science', 'drama'].map((m) => `${m}:${proj.filter((x) => x.mold === m).length}`).join('  ');
  el.innerHTML = shell('资产库', `
    ${card('模型权重（只读）', w.ok ? `<p class="muted">路径：${esc(w.data?.path)}</p>
      <p>存在：${badge(w.data?.exists ? 'yes' : 'no')} · 访问：${esc(w.data?.readonly ? '只读' : '可写')}</p>` : errorCard(errOf(w)))}
    ${card('项目资产分布', `<p class="muted">${esc(molds)}</p>
      <p class="muted">角色/参考图锁定与画廊为 P1 范围；当前仅提供权重状态与项目模具分布。</p>`)}
    ${card('说明', `<p class="muted">按 A-05 决策，:8899 微调台不再双写配置；平台是唯一配置写入口。权重目录只读，不在平台内修改。</p>`)}`, '/assets');
}

// ---------- 7 成片库 ----------
async function renderOutputs(el: HTMLElement): Promise<void> {
  const res = await api<Dict[]>('/outputs');
  if (!res.ok) { el.innerHTML = shell('成片库', errorCard(errOf(res)), '/outputs'); return; }
  const rows = res.data ?? [];
  el.innerHTML = shell('成片库', card('成片列表', table(['ID', '项目', '快照', 'QC', '归档', '路径', '操作'],
    rows.map((x) => [
      esc(x.id), link(`#/projects/${x.project_id}`, x.project_id), 'v' + (x.snapshot_version ?? '-'),
      badge(x.qc_pass ? 'pass' : 'fail'), badge(x.archived ? 'yes' : 'no'), esc(x.file_path),
      `<button class="btn sm" data-action="output-archive" data-id="${esc(x.id)}" data-archive="${x.archived ? 0 : 1}">${x.archived ? '取消归档' : '归档'}</button>`,
    ]))), '/outputs');
}

// ---------- 8 系统运维 ----------
async function renderOps(el: HTMLElement): Promise<void> {
  const [h, r, pf, lg] = await Promise.all([
    api<Dict[]>('/ops/health'), api<Dict>('/ops/resources'),
    api<Dict>('/ops:preflight'), api<Dict[]>('/ops/logs'),
  ]);
  const health = h.ok ? (h.data ?? []) : [];
  const res = r.ok ? r.data : null;
  const pre = pf.ok ? pf.data : null;
  const logs = lg.ok ? (lg.data ?? []) : [];
  el.innerHTML = shell('系统运维', `
    <div class="grid">
      ${card('健康探测', table(['服务', '状态', '说明'], health.map((x) => [esc(x.name), badge(x.status), esc(x.detail)])))}
      ${card('资源水位', `<p>可用内存 <b class="${res && !res.baseline_ok ? 'warn-text' : ''}">${res ? res.available_gb : '-'} GB</b></p>
        <p>磁盘可用 ${res ? res.disk_free_gb : '-'} GB</p>
        <p class="muted">基线 40 GB：${badge(res?.baseline_ok ? 'pass' : 'partial')}</p>`)}
    </div>
    ${card('启动前巡检', pre ? `<p>结论：${badge(pre.overall)}</p>
      ${table(['检查项', '状态', '说明'], (pre.checks ?? []).map((x: Dict) => [esc(x.name), badge(x.status), esc(x.detail)]))}` : errorCard(errOf(pf)))}
    ${card('清场门禁（高风险）', `<p class="muted">清场会真实释放 ComfyUI 显存与 Ollama 驻留模型，需输入 CONFIRM。</p>
      <div class="row">
        <button class="btn danger" data-action="purge" data-target="llm">卸载 LLM</button>
        <button class="btn danger" data-action="purge" data-target="comfy">释放 ComfyUI</button>
        <button class="btn danger" data-action="purge" data-target="all">全部清场</button>
      </div>`)}
    ${card('审计日志', table(['时间', '动作', '对象', '结果', '确认令牌'], logs.map((x) => [
      esc(fmtTime(x.ts)), esc(x.action), esc(x.target_id), badge(x.result), esc(x.confirm_token ?? '-'),
    ])))}`, '/ops');
}

// ---------- 9 系统设置 ----------
async function renderSettings(el: HTMLElement): Promise<void> {
  const res = await api<Dict>('/settings');
  if (!res.ok) { el.innerHTML = shell('系统设置', errorCard(errOf(res)), '/settings'); return; }
  const d = res.data!;
  el.innerHTML = shell('系统设置', `
    ${card('服务配置', table(['项', '值'], [
      ['UI 端口', String(d.ui_port)], ['API 端口', String(d.api_port)],
      ['根路径', esc(d.root)], ['快照保留', String(d.keep_recent) + ' 版'],
    ]))}
    ${card('硬约束', `<p class="muted">并发恒为 1 · 帧档位 49/73/97/121 · 清场门禁强制 · 状态文件 .tmp 原子写 · 快照不可变 · 被成片引用的快照不删。</p>`)}
    ${card('环境变量覆盖', `<p class="muted">ADMIN_ROOT / ADMIN_DATA_DIR / ADMIN_UI_PORT / ADMIN_API_PORT / ADMIN_MIN_FREE_GB。启动脚本见 backend/README。</p>`)}`, '/settings');
}

// ---------- 全局动作委托 ----------
async function doAct(r: Promise<ApiResponse<unknown>>, msg: string): Promise<void> {
  const res = await r;
  if (res.ok) { toast(msg); void render(); }
  else toast(`${msg}失败：${errOf(res)}`, 'err');
}

app.addEventListener('click', async (e) => {
  const btn = (e.target as HTMLElement).closest<HTMLElement>('[data-action]');
  if (!btn) return;
  const a = btn.dataset.action ?? '';
  const pid = btn.dataset.pid ?? '';
  const id = btn.dataset.id ?? '';
  const sid = btn.dataset.sid ?? '';
  try {
    switch (a) {
      case 'soft-delete':
        if (!confirmToken(`软删项目 ${id}`)) return;
        await doAct(api(`/projects/${id}`, { method: 'DELETE' }), '项目已软删');
        break;
      case 'config-preview': {
        const res = await api<Dict>(`/projects/${pid}/config:preview`, {
          method: 'POST', body: JSON.stringify(readConfig(app)),
        });
        const slot = document.getElementById('config-result');
        if (slot) {
          if (!res.ok) { slot.textContent = errOf(res); break; }
          const d = res.data ?? {};
          const src = d.preview_path ? `/api/fs/preview?path=${encodeURIComponent(String(d.preview_path))}` : '';
          slot.innerHTML = src
            ? `<div class="muted" style="margin-bottom:6px">来源：${d.source}${d.cached ? '（缓存命中）' : ''}</div><img src="${src}" alt="配置预览帧" style="max-width:100%;border:1px solid var(--line);border-radius:6px">`
            : `<div class="muted">暂无成片可预览（${d.source ?? 'no_media'}）。先执行试渲染生成镜头后再预览。</div>`;
        }
        break;
      }
      case 'trial-render':
        await doAct(api(`/projects/${pid}/config:trial-render`, {
          method: 'POST', body: JSON.stringify({ shot_id: sid, config: readConfig(app) }),
        }), '试渲染临时 state 已准备');
        break;
      case 'snapshot-save': {
        const f = app.querySelector<HTMLInputElement>('#snapshot-form input[name="note"]');
        await doAct(api(`/projects/${pid}/snapshots`, {
          method: 'POST', body: JSON.stringify({ note: f?.value ?? '' }),
        }), '快照已保存');
        break;
      }
      case 'snapshot-diff': {
        const from = app.querySelector<HTMLSelectElement>('#diff-from')?.value;
        const to = app.querySelector<HTMLSelectElement>('#diff-to')?.value;
        const res = await api<Dict>(`/projects/${pid}/snapshots:diff?from_version=${from}&to_version=${to}`);
        const slot = document.getElementById('diff-result');
        const changes = res.data?.changes ?? [];
        if (slot) slot.innerHTML = res.ok
          ? (changes.length ? table(['字段', '旧值', '新值', '类型'], changes.map((x: Dict) => [
              esc(x.field), esc(JSON.stringify(x.old)), esc(JSON.stringify(x.new)), esc(x.kind),
            ])) : '<p class="muted">两版配置无差异</p>')
          : errorCard(errOf(res));
        break;
      }
      case 'snapshot-rollback':
        if (!confirmToken(`回滚到 v${btn.dataset.v}`)) return;
        await doAct(api(`/projects/${pid}/snapshots:rollback`, {
          method: 'POST', body: JSON.stringify({ version: Number(btn.dataset.v), confirm_token: 'CONFIRM' }),
        }), `已回滚到 v${btn.dataset.v}`);
        break;
      case 'queue-start': {
        const t = confirmToken('启动渲染队列（将占用 GPU，串行执行）');
        if (!t) return;
        const res = await api(`/projects/${pid}/queue:start`, {
          method: 'POST', body: JSON.stringify({ skip_preflight: false, confirm_token: t }),
        });
        if (res.ok) { toast('队列已启动'); void render(); }
        else {
          const checks = (res.error?.detail as Dict)?.checks;
          toast(`启动被门禁拦截：${errOf(res)}${checks ? ' · ' + JSON.stringify(checks).slice(0, 160) : ''}`, 'err');
        }
        break;
      }
      case 'queue-pause':
        await doAct(api(`/projects/${pid}/queue:pause`, {
          method: 'POST', body: JSON.stringify({ action: btn.dataset.act }),
        }), `队列已${btn.dataset.act === 'pause' ? '暂停' : '恢复'}`);
        break;
      case 'shot-rerun': {
        const r = await api<Dict>(`/projects/${pid}/shots/${sid}:rerun`, {
          method: 'POST', body: JSON.stringify({ trial: true, note: 'from-ui' }),
        });
        if (!r.ok) { toast(errOf(r), 'err'); return; }
        const taskId = String(r.data?.task_id ?? '');
        toast(`镜头 ${sid} 重跑已启动，正在渲染…`);
        const poll = async () => {
          const s = await api<Dict>(`/rerun/tasks/${taskId}`);
          const st = s.data?.status;
          if (st === 'done') { toast(`镜头 ${sid} 重跑完成，用时 ${s.data?.elapsed_sec}s`); render(); return; }
          if (st === 'failed') { toast(`重跑失败：${s.data?.error ?? '未知'}`, 'err'); render(); return; }
          setTimeout(poll, 2000);
        };
        setTimeout(poll, 2000);
        break;
      }
      case 'shot-reset':
        if (!confirmToken(`重置镜头 ${sid}`)) return;
        await doAct(api(`/projects/${pid}/shots/${sid}:reset`, {
          method: 'POST', body: JSON.stringify({ confirm_token: 'CONFIRM' }),
        }), `镜头 ${sid} 已重置`);
        break;
      case 'output-archive':
        await doAct(api(`/outputs/${id}:archive`, {
          method: 'POST', body: JSON.stringify({ archive: btn.dataset.archive === '1' }),
        }), btn.dataset.archive === '1' ? '成片已归档' : '已取消归档');
        break;
      case 'purge':
        if (!confirmToken(`清场 ${btn.dataset.target}（释放真实服务内存）`)) return;
        await doAct(api('/ops/purge', {
          method: 'POST', body: JSON.stringify({ target: btn.dataset.target, confirm_token: 'CONFIRM' }),
        }), `清场 ${btn.dataset.target} 完成`);
        break;
    }
  } catch (err) {
    toast(`操作失败：${err instanceof Error ? err.message : String(err)}`, 'err');
  }
});

window.addEventListener('hashchange', () => { void render(); });
void render();
