// ut-export.js — 세션 데이터를 기기 밖으로 꺼낸다
// E-T-A 2차 / 2026.12
//
// 지금 기록은 localStorage 안에만 있어서 실험이 끝나도 그 폰에서 꺼낼 방법이 없다.
// 이 파일이 두 가지를 내보낸다.
//   eta-ut-<시각>.json      원본 전체. 무손실 백업
//   eta-events-<시각>.csv   이벤트를 한 줄씩 펼친 것. 분석에 바로 들어간다
//
// 폰에서는 공유 시트(navigator.share)를 먼저 쓴다. iOS Safari는 <a download>가
// 파일로 저장되지 않고 새 탭에 열리는 경우가 있어서, 공유 시트 쪽이 확실하다.
// 공유가 없으면 평범한 다운로드로 내려간다.

const PREFIX = 'oy-ut-v1:';

// ───────────────────────────────────────────────────────── 내보내기
export async function exportJson() {
  const bundle = {
    exported_at: new Date().toISOString(),
    schema: PREFIX.slice(0, -1),
    user_agent: navigator.userAgent,
    viewport: `${innerWidth}x${innerHeight}`,
    device_pixel_ratio: devicePixelRatio,
    data: {},
  };
  for (const key of Object.keys(localStorage)) {
    if (!key.startsWith(PREFIX)) continue;
    bundle.data[key] = readJson(key) ?? localStorage.getItem(key);
  }
  const n = Object.keys(bundle.data['oy-ut-v1:index']?.trials ?? {}).length;
  await save(JSON.stringify(bundle, null, 2),
             `eta-ut-${stamp()}.json`, 'application/json');
  return n;
}

export async function exportCsv() {
  const trials = readJson(PREFIX + 'index')?.trials ?? {};
  const rows = [];
  for (const [tid, t] of Object.entries(trials)) {
    for (const e of (readJson(PREFIX + 'ev:' + tid) ?? [])) {
      rows.push({
        // 시행 정보 — 조건을 사후에 검증할 수 있게 통째로 붙인다
        trial_id: tid,
        participant_id: t.participant_id,
        condition: t.condition,
        task_id: t.task_id,
        skinscan_position: t.skinscan_position,
        category_entry: t.category_entry,
        service_order: t.service_order,
        researcher_judgment: t.researcher_judgment,
        // 이벤트
        event_seq: e.event_seq,
        event_type: e.event_type,
        epoch_ms: e.epoch_ms,          // 아이트래킹과 맞추는 기준점
        elapsed_ms: e.elapsed_ms,      // 과제 시작부터 (monotonic)
        screen_before: e.screen_before,
        screen_after: e.screen_after,  // 이 둘이 곧 경로다
        element_id: e.element_id,
        detail: e.detail,
      });
    }
  }
  if (!rows.length) { alert('내보낼 기록이 없습니다.'); return 0; }

  const cols = Object.keys(rows[0]);
  const esc = v => `"${String(v ?? '').replace(/"/g, '""')}"`;
  // BOM을 붙여야 엑셀에서 한글이 안 깨진다
  const csv = '﻿' + [cols.join(','),
    ...rows.map(r => cols.map(c => esc(r[c])).join(','))].join('\r\n');

  await save(csv, `eta-events-${stamp()}.csv`, 'text/csv;charset=utf-8');
  return rows.length;
}

// ───────────────────────────────────────────────────────── 저장
async function save(text, filename, type) {
  const blob = new Blob([text], { type });
  const file = new File([blob], filename, { type });

  // 폰: 공유 시트 → 파일앱 저장 / 카톡 전송 / 에어드롭 중 고르게 한다
  if (navigator.canShare?.({ files: [file] })) {
    try { await navigator.share({ files: [file], title: filename }); return; }
    catch (err) { if (err.name === 'AbortError') return; }  // 사용자가 취소
  }
  // 데스크톱: 평범한 다운로드
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement('a'), { href: url, download: filename });
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function readJson(key) {
  try { return JSON.parse(localStorage.getItem(key)); } catch { return null; }
}
function stamp() {
  return new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '');
}

// ───────────────────────────────────────────────────────── 버튼
// 참가자에게는 보이면 안 되므로 ?researcher=1 일 때만 띄운다.
export function mountExportBar(show) {
  if (!show || document.getElementById('ut-export-bar')) return;

  const bar = document.createElement('div');
  bar.id = 'ut-export-bar';
  bar.style.cssText = [
    'position:fixed', 'right:10px', 'bottom:76px', 'z-index:99999',
    'display:flex', 'gap:6px', 'font:600 12px/1 system-ui,sans-serif',
  ].join(';');

  for (const [label, fn] of [['CSV', exportCsv], ['JSON', exportJson]]) {
    const b = document.createElement('button');
    b.textContent = label;
    b.style.cssText = [
      'padding:8px 12px', 'border-radius:8px', 'border:1px solid #CFD4CC',
      'background:#fff', 'color:#232824', 'box-shadow:0 1px 4px rgba(0,0,0,.14)',
      'cursor:pointer',
    ].join(';');
    b.onclick = async () => {
      b.disabled = true;
      const before = b.textContent;
      try {
        const n = await fn();
        b.textContent = `${n}건`;
      } catch (err) {
        b.textContent = '실패';
        console.error('[ut-export]', err);
      }
      setTimeout(() => { b.textContent = before; b.disabled = false; }, 1800);
    };
    bar.appendChild(b);
  }
  document.body.appendChild(bar);
}
