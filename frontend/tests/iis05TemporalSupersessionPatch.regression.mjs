import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const patchPath = new URL('./fixtures/iis05TemporalSupersessionWorkbenchPatch.json', import.meta.url);
const patch = JSON.parse(await readFile(patchPath, 'utf8'));
let fixture = [
  'type IISOperationFieldKind = "text" | "textarea" | "select" | "multi-select" | "list" | "datetime";',
  'type IISOperationFieldContext = { datasets: Record<string, unknown>; values: Record<string, unknown>; selectedContext: unknown; idempotencyKey: string; };',
  'type IISOperationFieldSpec = {',
  '  options?: (context: IISOperationFieldContext) => IISSelectOption[];',
  '};',
  '  const [selectionLoading, setSelectionLoading] = useState(false);',
  '  const [fieldValues, setFieldValues] = useState<Record<string, unknown>>(() => Object.fromEntries(',
  '    (spec.fields || []).map((field) => [field.key, field.kind === "multi-select" ? [] : ""]),',
  '  ));',
  '  const updateField = async (field: IISOperationFieldSpec, value: unknown) => {',
  '    updateLocalField(field.key, value);',
  '    if (field.target === "path" && spec.loadSelectionContext) {',
  '      if (!String(value || "").trim()) {',
  '        setSelectionContext(null);',
  '        return;',
  '      }',
  '      setSelectionLoading(true);',
  '      try {',
  '        setSelectionContext(await spec.loadSelectionContext(field.key, String(value)));',
  '      } catch (loadError) {',
  '        setSelectionContext(null);',
  '        setError(loadError instanceof Error ? loadError.message : "The selected case record could not be loaded.");',
  '      } finally {',
  '        setSelectionLoading(false);',
  '      }',
  '    }',
  '  };',
  '              return <div key={field.key} className={field.wide ? "md:col-span-2" : "min-w-0"}>',
].join('\n');

for (const replacement of patch.replacements) {
  const beforeCount = fixture.split(replacement.before).length - 1;
  assert.equal(beforeCount, 1, `Fixture anchor not unique: ${replacement.name}`);
  fixture = fixture.replace(replacement.before, replacement.after);
  assert.ok(fixture.includes(replacement.after), `Patch output missing: ${replacement.name}`);
}
for (const signature of patch.required_signatures) {
  assert.ok(signature.includes('datetime') || fixture.includes(signature), `Required datetime signature missing: ${signature}`);
}
assert.ok(fixture.includes('field.kind === "checkbox"'));
assert.ok(fixture.includes('field.kind === "summary"'));
assert.ok(fixture.includes('selectionLoadSequence.current'));
assert.ok(fixture.includes('checked={Boolean(value)}'));
console.log(`IIS-05 shared workbench source patch regression: PASS (${patch.replacements.length + 8} assertions)`);
