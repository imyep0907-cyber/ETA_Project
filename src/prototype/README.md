# prototype

UT 프로토타입(`oliveyoungeta.netlify.app`)에 붙이는 코드. 프로토타입 본체는 별도 저장소.

## ut-export.js — 세션 데이터 내보내기

기록이 브라우저 `localStorage` 안에만 남아, 실험이 끝나도 그 기기에서 꺼낼 방법이 없다.
이 파일이 두 가지를 내보낸다.

| 파일 | 쓰임 |
|---|---|
| `eta-events-<시각>.csv` | 이벤트를 한 줄씩 펼친 것. 분석에 바로 들어간다 |
| `eta-ut-<시각>.json` | 원본 전체. 무손실 백업 |

### 붙이는 법

`ut-config.js` 옆에 두고 두 줄 추가한다.

```js
import { mountExportBar } from './ut-export.js';
mountExportBar(study.ut && study.researcher);
```

`?researcher=1` 일 때만 버튼이 떠서 참가자에게는 보이지 않는다.

### 설계 메모

- 폰에서는 공유 시트(`navigator.share`)를 먼저 쓴다. iOS Safari는 `<a download>` 가
  파일로 저장되지 않고 새 탭에 열리는 경우가 있다. 공유 시트면 파일앱 저장·카톡 전송을
  그 자리에서 고를 수 있다. 공유 API가 없으면 평범한 다운로드로 내려간다.
- CSV에 BOM을 붙여 엑셀에서 한글이 깨지지 않게 했다.
- 시행 정보(`condition`, `skinscan_position`, `service_order`)를 매 행에 붙여,
  사후에 조건을 검증할 수 있다.

### CSV 주요 열

| 열 | 뜻 |
|---|---|
| `screen_before` / `screen_after` | 화면 이동 = **경로** |
| `epoch_ms` | 아이트래킹과 시간을 맞추는 기준점 |
| `elapsed_ms` | 과제 시작부터의 경과 (monotonic) |
| `researcher_judgment` | 진행자 성공/실패 판정 |
