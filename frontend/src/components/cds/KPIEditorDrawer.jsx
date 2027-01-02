import { businessLabel } from '../../utils/semanticLabels';
import { useState } from 'react';
import { Gauge } from 'lucide-react';
import { visibleDimensions } from '../../utils/dashboardViewModel';
import { AGGREGATION_LABELS, aggregationsFor, DECIMAL_OPTIONS, draftProblem, kpiChange, kpiDraft, SCALE_OPTIONS, usableMeasures } from '../../utils/editDrafts';
import EditPanel from '../edit/EditPanel';
import FormulaField from '../edit/FormulaField';
import { ColorField, Row, Section, Segmented, SelectField, TextField, Toggle, WidgetFilters } from '../edit/fields';

/** Builder and styling of one KPI. In the recommendations (`modal`) only what belongs to the KPI itself is shown. */
export const KpiEditor = ({ draft: d, onChange, models, modelOf, valuesOf, count, formulaResult, problem, modal = false, ...actions }) => {
  const model = modelOf(d.source_model_id);
  const measures = usableMeasures(model);
  const dimensions = visibleDimensions(model);
  const measure = measures.find((m) => m.technical_name === d.measure);
  const calculate = (patch) => onChange({ calculationChanged: true, ...patch });
  const changeModel = (id) => {
    const list = usableMeasures(modelOf(id));
    const next = list.find((m) => m.technical_name === d.measure) || list[0];
    calculate({ source_model_id: id, measure: next?.technical_name || '', aggregation: aggregationsFor(next)[0], formulaOn: false, formula: '', filters: [], unit: '', title: next ? businessLabel(next.technical_name, next) : d.title });
  };
  const builder = (
    <>
      <Section title="Data">
        {models.length > 0 && <SelectField label="Source model" value={d.source_model_id} options={models.map((m) => [m.id, m.label])} onChange={changeModel} />}
        <TextField label="Title" value={d.title} onChange={(title) => onChange({ title })} />
      </Section>
      <Section title="Calculation">
        <Segmented value={d.formulaOn} options={[[false, 'Measure'], [true, 'Formula']]} onChange={(on) => calculate({ formulaOn: on, ...(on && !d.formula ? { formula: d.measure } : {}) })} />
        {d.formulaOn ? (
          <>
            <FormulaField value={d.formula} onChange={(formula) => calculate({ formula })} measures={measures} dimensions={dimensions} fields={model?.fields || []} result={formulaResult} />
            <Row>
              <SelectField label="Result is" value={d.format} options={[['auto', 'Automatic'], ['number', 'A number'], ['currency', 'An amount'], ['percent', 'A percentage'], ['days', 'Days']]} onChange={(format) => calculate({ format })} />
              <TextField label="Unit" value={d.unit} placeholder="Optional" onChange={(unit) => calculate({ unit: unit.slice(0, 6) })} />
            </Row>
          </>
        ) : (
          <Row>
            <SelectField label="Measure" value={d.measure} options={measures.map((m) => [m.technical_name, m.label || m.technical_name])} onChange={(v) => calculate({ measure: v, aggregation: aggregationsFor(measures.find((m) => m.technical_name === v))[0], unit: '' })} />
            <SelectField label="Aggregation" value={aggregationsFor(measure).includes(d.aggregation) ? d.aggregation : aggregationsFor(measure)[0]} options={aggregationsFor(measure).map((a) => [a, AGGREGATION_LABELS[a]])} onChange={(aggregation) => calculate({ aggregation })} />
          </Row>
        )}
        {modal && !d.formulaOn && formulaResult && <p className="edit-check is-ok" role="status"><span>Result: <strong>{formulaResult}</strong></span></p>}
      </Section>
      <Section title="Comparison">
        <Toggle label="Compare with prior year" checked={d.showPrior} onChange={(showPrior) => onChange({ showPrior })} />
      </Section>
      <Section title="Filters for this KPI only">
        <WidgetFilters filters={d.filters} dimensions={dimensions} valuesOf={(f) => valuesOf(d.source_model_id, f)} onChange={(filters) => onChange({ filters })} />
      </Section>
    </>
  );
  const styling = (
    <>
      <Section title="Number">
        <Row>
          <SelectField label="Number scale" value={d.scale} options={SCALE_OPTIONS} onChange={(scale) => onChange({ scale })} />
          <SelectField label="Decimals" value={String(d.decimals)} options={DECIMAL_OPTIONS} onChange={(decimals) => onChange({ decimals })} />
        </Row>
        <ColorField label="Value colour" value={d.valueColor} fallback="#0F2747" onChange={(valueColor) => onChange({ valueColor: valueColor || undefined })} />
      </Section>
      <Section title="Card">
        <ColorField label="Background" value={d.backgroundColor} fallback="#FFFFFF" swatches={['#FFFFFF', '#F4F8FD', '#EEF6F3', '#FDF6EC', '#F5F3FB']} onChange={(backgroundColor) => onChange({ backgroundColor: backgroundColor || undefined })} />
        <ColorField label="Top line" value={d.borderColor} onChange={(borderColor) => onChange({ borderColor: borderColor || undefined })} />
        {count > 0 && <SelectField label="Position" value={d.position} options={Array.from({ length: count }, (_, i) => [i + 1, i + 1])} onChange={(v) => onChange({ position: Number(v) })} />}
      </Section>
    </>
  );
  return <EditPanel kind="KPI" title={d.title} icon={Gauge} problem={problem} modal={modal} tabs={[['builder', 'Builder', builder], ['styling', 'Styling', styling]]} {...actions} />;
};

/** The KPI editor on the recommendations page. */
const KPIEditorDrawer = ({ scoredKpi, modelId, classifiedModel, resultOf, valuesOf, onSave, onCancel }) => {
  const [draft, setDraft] = useState(() => kpiDraft({ kpi: scoredKpi.kpi, source_model_id: modelId }));
  const kpi = kpiChange(draft, scoredKpi.kpi, classifiedModel);
  return (
    <KpiEditor
      modal
      draft={draft}
      onChange={(patch) => setDraft((prev) => ({ ...prev, ...patch }))}
      models={[]}
      modelOf={() => classifiedModel}
      valuesOf={valuesOf}
      count={0}
      formulaResult={resultOf(kpi)}
      problem={draftProblem({ kind: 'kpi', draft }, classifiedModel)}
      applyLabel="Save KPI"
      onApply={() => onSave({ ...scoredKpi, kpi, is_edited: true })}
      onCancel={onCancel}
    />
  );
};

export default KPIEditorDrawer;
