// 계약 JSON Schema(contracts/registry_api.schema.json)로 응답을 검사한다.
import Ajv2020, { type ValidateFunction } from 'ajv/dist/2020';
import schema from '../../../contracts/registry_api.schema.json';

const ajv = new Ajv2020({ allErrors: true, strict: true, strictTypes: false });
ajv.addKeyword('x-contract-version');
// pydantic이 판별 유니온(CR-005 PartSearchCriterionIn)에 붙이는 OpenAPI 표기. 검사는 oneOf와 각 모델의 kind const가 하므로
// 주석 키워드로만 등록한다(ajv의 discriminator 옵션은 mapping을 지원하지 않는다)
ajv.addKeyword('discriminator');
ajv.addSchema(schema, 'registry');

export type DefName = keyof typeof schema.$defs;
/** 'ClassNode[]'처럼 뒤에 []를 붙이면 그 def 항목의 배열이다. 계약에는 목록 응답(A-15 등)의 배열 def가 따로 없다 */
export type DefRef = DefName | `${DefName}[]`;

const listValidators = new Map<DefName, ValidateFunction>();

function itemValidator(def: DefName): ValidateFunction {
  const validate = ajv.getSchema(`registry#/$defs/${def}`);
  if (!validate) throw new Error(`스키마에 ${def}가 없습니다`);
  return validate;
}

function validatorOf(def: DefRef): ValidateFunction {
  if (!def.endsWith('[]')) return itemValidator(def as DefName);
  const item = def.slice(0, -2) as DefName;
  itemValidator(item);
  let validate = listValidators.get(item);
  if (!validate) {
    validate = ajv.compile({ type: 'array', items: { $ref: `registry#/$defs/${item}` } });
    listValidators.set(item, validate);
  }
  return validate;
}

/** 통과하지 못하면 오류 목록을 담아 던진다 */
export function assertMatches(def: DefRef, data: unknown): void {
  const validate = validatorOf(def);
  if (!validate(data)) throw new Error(`${def} 불일치: ${ajv.errorsText(validate.errors, { separator: '\n' })}`);
}
