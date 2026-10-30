// 계약 JSON Schema(contracts/registry_api.schema.json)로 응답을 검사한다.
import Ajv2020 from 'ajv/dist/2020';
import schema from '../../../contracts/registry_api.schema.json';

const ajv = new Ajv2020({ allErrors: true, strict: true, strictTypes: false });
ajv.addKeyword('x-contract-version');
ajv.addSchema(schema, 'registry');

export type DefName = keyof typeof schema.$defs;

/** 통과하지 못하면 오류 목록을 담아 던진다 */
export function assertMatches(def: DefName, data: unknown): void {
  const validate = ajv.getSchema(`registry#/$defs/${def}`);
  if (!validate) throw new Error(`스키마에 ${def}가 없습니다`);
  if (!validate(data)) throw new Error(`${def} 불일치: ${ajv.errorsText(validate.errors, { separator: '\n' })}`);
}
