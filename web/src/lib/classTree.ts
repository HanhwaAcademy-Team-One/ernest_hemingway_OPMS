// 분류 트리(A-15 ClassNode) 순수 함수. 컴포넌트가 아닌 중립 모듈이라 Layout·ClassPicker·ClassPanel이 순환 없이 함께 쓴다(CR-005 CF6).
// 트리와 부품 수는 서버 값 그대로이고, 여기서는 표시 순서·경로·거르기만 정한다.
import type { ClassNode } from '../contract.gen';

/** 빠른 버튼 수(CF2). 화면 밀도 값이라 서버 규칙(settings.yaml)이 아니다.
 * 1280px에서 라벨 10rem × 6 + '전체'·'분류 더보기'가 한 줄에 들어가고, 모바일에서는 두세 줄이 된다 */
export const QUICK_CLASS_COUNT = 6;

/** 트리에서 리프 클래스만 순서대로 */
export function leafClasses(nodes: ClassNode[]): ClassNode[] {
  return nodes.flatMap((n) => (n.leaf ? [n] : leafClasses(n.children)));
}

/** 부품 수 내림차순 리프 n개. 동점이면 라벨의 한국어 순서(CF1) */
export function topClasses(tree: ClassNode[], n: number): ClassNode[] {
  return [...leafClasses(tree)]
    .sort((a, b) => b.part_count - a.part_count || a.label.localeCompare(b.label, 'ko'))
    .slice(0, Math.max(0, n));
}

/** 뿌리부터 code 노드까지의 경로. 없으면 null */
export function findPath(tree: ClassNode[], code: string): ClassNode[] | null {
  for (const node of tree) {
    if (node.code === code) return [node];
    const rest = findPath(node.children, code);
    if (rest) return [node, ...rest];
  }
  return null;
}

/** 라벨·코드 부분 일치(대소문자 무시)인 노드와 그 조상만 남긴다. 맞은 노드는 하위를 모두 남긴다(하위를 고를 수 있게).
 * 빈 글이면 트리 그대로. 표시 목록만 줄인다 */
export function filterTree(tree: ClassNode[], text: string): ClassNode[] {
  const needle = text.trim().toLocaleLowerCase();
  if (!needle) return tree;
  const hit = (n: ClassNode) => n.label.toLocaleLowerCase().includes(needle) || n.code.toLocaleLowerCase().includes(needle);
  return tree.flatMap((n) => {
    if (hit(n)) return [n];
    const children = filterTree(n.children, needle);
    return children.length ? [{ ...n, children }] : [];
  });
}
