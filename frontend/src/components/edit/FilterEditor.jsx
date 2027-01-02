import { Filter } from 'lucide-react';
import { timeGrain, visibleDimensions } from '../../utils/dashboardViewModel';
import { CONTROL_TYPES } from '../../utils/editDrafts';
import EditPanel from './EditPanel';
import { Row, Section, SelectField, TextField, Toggle } from './fields';

/** One input filter: its model and field, how values are picked, and the models it works on. */
const FilterEditor = ({ draft: d, onChange, models, modelOf, rowsOf, matchFor, problem, ...actions }) => {
  const dimensions = visibleDimensions(modelOf(d.source_model_id));
  const sample = rowsOf(d.source_model_id)[0]?.[d.field];
  const isTime = Boolean(timeGrain(d.field, sample));
  const isDate = /^\d{4}-?\d{2}/.test(String(sample ?? ''));
  const pick = (source_model_id, field) => {
    const dim = visibleDimensions(modelOf(source_model_id)).find((x) => x.technical_name === field);
    const time = Boolean(timeGrain(field, rowsOf(source_model_id)[0]?.[field]));
    onChange({
      source_model_id, field, granularity: '', title: dim?.label || field, linked: matchFor({ source_model_id, technicalFieldName: field }),
      ...(CONTROL_TYPES.find((c) => c.id === d.controlType)?.time && !time ? { controlType: 'multi_select_dropdown', selectionMode: 'multi' } : {}),
    });
  };
  const others = models.filter((m) => m.id !== d.source_model_id);
  const body = (
    <>
      <Section title="Data">
        <SelectField label="Source model" value={d.source_model_id} options={models.map((m) => [m.id, m.label])} onChange={(id) => pick(id, visibleDimensions(modelOf(id)).find((x) => x.technical_name === d.field)?.technical_name || visibleDimensions(modelOf(id))[0]?.technical_name || '')} />
        <SelectField label="Field" value={d.field} options={dimensions.map((x) => [x.technical_name, x.label || x.technical_name])} onChange={(field) => pick(d.source_model_id, field)} />
        {isTime && isDate && <SelectField label="Show as" value={d.granularity} options={[['', 'Month and year'], ['year', 'Year'], ['month', 'Month']]} onChange={(granularity) => onChange({ granularity })} />}
      </Section>
      <Section title="Input">
        <TextField label="Title" value={d.title} onChange={(title) => onChange({ title })} />
        <Row>
          <SelectField
            label="Control"
            value={d.controlType}
            options={CONTROL_TYPES.filter((c) => !c.time || isTime || c.id === d.controlType).map((c) => [c.id, c.label])}
            onChange={(controlType) => onChange({ controlType, selectionMode: CONTROL_TYPES.find((c) => c.id === controlType).mode })}
          />
        </Row>
        <Toggle label="Show in the filter bar" checked={d.enabled} onChange={(enabled) => onChange({ enabled })} />
      </Section>
      {others.length > 0 && (
        <Section title="Also filters these models">
          {others.map((m) => (
            <SelectField key={m.id} label={m.label} value={d.linked[m.id] || ''} options={[['', 'Not filtered'], ...visibleDimensions(modelOf(m.id)).map((x) => [x.technical_name, x.label || x.technical_name])]} onChange={(field) => onChange({ linked: { ...d.linked, [m.id]: field } })} />
          ))}
        </Section>
      )}
    </>
  );
  return <EditPanel kind="Input filter" title={d.title} icon={Filter} problem={problem} tabs={[['builder', 'Builder', body]]} {...actions} />;
};

export default FilterEditor;
