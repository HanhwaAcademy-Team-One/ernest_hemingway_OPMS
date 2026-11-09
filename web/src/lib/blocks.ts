// 파싱 블록의 표시 규칙. 근거 패널(검토 화면)과 분할 확인 화면이 같게 쓴다.
import type { BlockView } from '../contract.gen';

/** 블록 위치 표기: 시트·셀 / 쪽·블록 / 블록 번호 */
export const position = (b: BlockView) => (b.sheet ? `${b.sheet}!${b.cell ?? ''}` : b.page ? `p${b.page}·${b.block_id}` : b.block_id);

/** 공통 블록의 바탕색 */
export const COMMON_BG = 'bg-slate-sunk text-on-surface-variant';

/** 오류가 있는 속성의 근거 위치. 속성 표의 오류 행과 같은 바탕색이고, 다른 근거를 강조하는 중에도 남는다.
 *  오류 위치 자체를 강조하면 다른 강조와 같은 노랑이 된다 */
export const ERROR_BG = 'bg-status-err-soft/40';
