import {
  AreaChart, BarChart3, BarChartHorizontal, ChartColumnStacked, ChartNoAxesCombined, ChartScatter, CircleDashed, Grid3x3, Layers, LineChart, PieChart, Table2, TrendingUp,
} from 'lucide-react';
import { CHART_TYPES, chartTypeHint, completeChart, titleForFields } from '../../utils/chartTypes';
import { visibleDimensions } from '../../utils/dashboardViewModel';
import { AGGREGATION_LABELS, aggregationsFor, DECIMAL_OPTIONS, SCALE_OPTIONS, usableMeasures } from '../../utils/editDrafts';
import EditPanel from './EditPanel';
import FormulaField from './FormulaField';
import { ColorField, Row, Section, Segmented, SelectField, TextField, Toggle, WidgetFilters } from './fields';

const ICONS = {
  bar_column: BarChart3, stacked_bar_column: ChartColumnStacked, line: LineChart, area: AreaChart, combination_column_line: ChartNoAxesCombined,
  donut: CircleDashed, pie: PieChart, waterfall: TrendingUp, heat_map: Grid3x3, stacked_area: Layers, scatterplot: ChartScatter, bullet: BarChartHorizontal, table: Table2,
};
const named = (list) => list.map((f) => [f.technical_name, f.label || f.technical_name]);
const onOff = (v) => (v === undefined ? 'auto' : v ? 'on' : 'off');
const AUTO_ON_OFF = [['auto', 'Automatic'], ['on', 'Show'], ['off', 'Hide']];
const fromOnOff = (v) => ({ on: true, off: false }[v]);

/** Builder and styling of one chart. `onChange` gets a patch for the draft; the dashboard follows at once. */
const ChartEditor = ({ draft: d, onChange, models, modelOf, rowsOf, valuesOf, count, formulaResult, problem, ...actions }) => {
  const model = modelOf(d.source_model_id);
  const measures = usableMeasures(model);
  const dimensions = visibleDimensions(model);
  const fields = { measures, dimensions, rows: rowsOf(d.source_model_id) };
  const asChart = (x) => ({ chart_type: x.chart_type, measure: x.measure, secondary_measure: x.secondary_measure || null, dimensions: [...new Set([x.dimension, x.dimension2])].filter(Boolean) });

  // Fields the type needs are filled in, and the title follows the fields until the user types one.
  const changeFields = (patch) => {
    const before = asChart(d);
    const newType = 'chart_type' in patch;
    // A field that only the previous type needed goes again with the next type.
    const chosen = asChart({ ...d, ...(newType ? d.filledIn : {}), ...patch });
    const next = newType ? completeChart(chosen, fields) : chosen;
    const same = next.measure === before.measure && next.dimensions.join() === before.dimensions.join();
    onChange({
      ...patch,
      filledIn: newType ? {
        ...(next.secondary_measure && !chosen.secondary_measure ? { secondary_measure: '' } : {}),
        ...(next.dimensions.length > chosen.dimensions.length ? { dimension2: '' } : {}),
      } : {},
      secondary_measure: next.secondary_measure || '',
      dimension: next.dimensions[0] || '',
      dimension2: next.dimensions[1] || '',
      ...(d.titleTyped || d.formulaOn ? {} : !same ? { title: titleForFields(next, model) } : newType && next.chart_type !== 'waterfall' ? { title: d.title.replace(/^Change in /, '') } : {}),
      ...(next.measure === before.measure ? {} : { aggregation: aggregationsFor(measures.find((m) => m.technical_name === next.measure))[0], aggregation_chosen: false }),
    });
  };
  const changeModel = (id) => {
    const next = modelOf(id);
    const [m, dims] = [usableMeasures(next), visibleDimensions(next)];
    const keep = (list, name, other = '') => (list.some((x) => x.technical_name === name) ? name : other);
    const measure = keep(m, d.measure, m[0]?.technical_name || '');
    const dimension = keep(dims, d.dimension, dims[0]?.technical_name || '');
    const dimension2 = keep(dims, d.dimension2);
    onChange({
      source_model_id: id, measure, dimension, dimension2, filters: [], formulaOn: false, formula: '',
      secondary_measure: keep(m, d.secondary_measure),
      aggregation: aggregationsFor(m.find((x) => x.technical_name === measure))[0],
      aggregation_chosen: false,
      ...(d.titleTyped ? {} : { title: titleForFields({ measure, dimensions: [dimension, dimension2].filter(Boolean) }, next) }),
    });
  };
  const measure = measures.find((m) => m.technical_name === d.measure);
  const isTable = d.chart_type === 'table';
  const hint = d.formulaOn ? '' : chartTypeHint(asChart(d), fields);

  const builder = (
    <>
      <Section title="Data">
        <SelectField label="Source model" value={d.source_model_id} options={models.map((m) => [m.id, m.label])} onChange={changeModel} />
        <div className="edit-field">
          <span className="edit-label">Chart type</span>
          <div className="edit-types">
            {CHART_TYPES.map((t) => {
              const Icon = ICONS[t.id];
              return <button key={t.id} type="button" aria-pressed={d.chart_type === t.id} title={t.label} onClick={() => changeFields({ chart_type: t.id })}><Icon size={17} /><span>{t.label.replace('Combination ', '').replace('Analytical ', '')}</span></button>;
            })}
          </div>
          {hint && <p className="edit-hint is-warning">{hint}</p>}
        </div>
      </Section>
      <Section title="Measures">
        <Segmented
          value={d.formulaOn}
          options={[[false, 'Measure'], [true, 'Formula']]}
          onChange={(on) => onChange({ formulaOn: on, ...(on && !d.formula ? { formula: d.measure } : {}) })}
        />
        {d.formulaOn ? (
          <>
            <TextField label="Name of the result" value={d.formula_label} placeholder="Gross Margin %" onChange={(formula_label) => onChange({ formula_label, ...(d.titleTyped || !formula_label.trim() ? {} : { title: `${formula_label.trim()} by ${dimensions.find((x) => x.technical_name === d.dimension)?.label.replace(/ Name$/, '') || 'Category'}` }) })} />
            <FormulaField value={d.formula} onChange={(formula) => onChange({ formula })} measures={measures} dimensions={dimensions} fields={model?.fields || []} result={formulaResult} />
            <SelectField label="Result is" value={d.format} options={[['auto', 'Automatic'], ['number', 'A number'], ['currency', 'An amount'], ['percent', 'A percentage'], ['days', 'Days']]} onChange={(format) => onChange({ format })} />
          </>
        ) : (
          <Row>
            <SelectField label="Measure" value={d.measure} options={named(measures)} onChange={(v) => changeFields({ measure: v })} />
            <SelectField label="Aggregation" value={d.aggregation} options={aggregationsFor(measure).map((a) => [a, AGGREGATION_LABELS[a]])} onChange={(aggregation) => onChange({ aggregation, aggregation_chosen: true })} />
          </Row>
        )}
        <SelectField label="Second measure" value={d.secondary_measure} options={[['', 'None'], ...named(measures.filter((m) => d.formulaOn || m.technical_name !== d.measure))]} onChange={(v) => changeFields({ secondary_measure: v })} />
      </Section>
      <Section title="Dimensions">
        <Row>
          <SelectField label="Dimension" value={d.dimension} options={named(dimensions)} onChange={(v) => changeFields({ dimension: v })} />
          <SelectField label="Second dimension" value={d.dimension2} options={[['', 'None'], ...named(dimensions.filter((x) => x.technical_name !== d.dimension))]} onChange={(v) => changeFields({ dimension2: v })} />
        </Row>
      </Section>
      <Section title="Sort and rank">
        <Row>
          <SelectField label="Show" value={d.rankMode} options={[['all', 'Automatic'], ['top5', 'Highest'], ['bottom5', 'Lowest']]} onChange={(rankMode) => onChange({ rankMode })} />
          {d.rankMode !== 'all' && <SelectField label="How many" value={d.rankCount} options={[3, 5, 8, 10].map((n) => [n, n])} onChange={(v) => onChange({ rankCount: Number(v) })} />}
        </Row>
        {!isTable && <SelectField label="Order" value={d.sortBy} options={[['value_desc', 'Largest first'], ['value_asc', 'Smallest first'], ['name_asc', 'Name, A to Z'], ['name_desc', 'Name, Z to A']]} onChange={(sortBy) => onChange({ sortBy })} />}
        <Toggle label="Compare with prior year" checked={d.showPrior} onChange={(showPrior) => onChange({ showPrior })} />
      </Section>
      <Section title="Filters for this chart only">
        <WidgetFilters filters={d.filters} dimensions={dimensions} valuesOf={(f) => valuesOf(d.source_model_id, f)} onChange={(filters) => onChange({ filters })} />
      </Section>
    </>
  );
  const styling = (
    <>
      <Section title="Text">
        <TextField label="Title" value={d.title} onChange={(title) => onChange({ title, titleTyped: true })} />
        <TextField label="Subtitle" value={d.subtitle} placeholder="Optional" onChange={(subtitle) => onChange({ subtitle })} />
        <SelectField label="Title size" value={d.titleFontSize || ''} options={[['', 'Standard'], [12, 'Small'], [16, 'Large'], [18, 'Extra large']]} onChange={(v) => onChange({ titleFontSize: v ? Number(v) : undefined })} />
        <ColorField label="Title colour" value={d.titleColor} fallback="#0F2747" onChange={(titleColor) => onChange({ titleColor: titleColor || undefined })} />
      </Section>
      <Section title="Chart">
        {!isTable && <ColorField label="Series colour" value={d.color} onChange={(color) => onChange({ color })} />}
        <Row>
          <SelectField label="Number scale" value={d.scale} options={SCALE_OPTIONS} onChange={(scale) => onChange({ scale })} />
          <SelectField label="Decimals" value={String(d.decimals)} options={DECIMAL_OPTIONS} onChange={(decimals) => onChange({ decimals })} />
        </Row>
        {!isTable && (
          <>
            <Segmented label="Legend" value={d.legendPosition || 'top'} options={[['top', 'Top'], ['bottom', 'Bottom'], ['right', 'Right'], ['none', 'Hide']]} onChange={(legendPosition) => onChange({ legendPosition })} />
            <Segmented label="Data labels" value={onOff(d.dataLabelsVisible)} options={AUTO_ON_OFF} onChange={(v) => onChange({ dataLabelsVisible: fromOnOff(v) })} />
            <Segmented label="Gridlines" value={onOff(d.gridlines)} options={AUTO_ON_OFF} onChange={(v) => onChange({ gridlines: fromOnOff(v) })} />
            <Segmented label="Value axis" value={onOff(d.axisLabels)} options={AUTO_ON_OFF} onChange={(v) => onChange({ axisLabels: fromOnOff(v) })} />
          </>
        )}
      </Section>
      {!isTable && (
        <Section title="Card">
          <ColorField label="Background" value={d.backgroundColor} fallback="#FFFFFF" swatches={['#FFFFFF', '#F4F8FD', '#EEF6F3', '#FDF6EC', '#F5F3FB']} onChange={(backgroundColor) => onChange({ backgroundColor: backgroundColor || undefined })} />
          <ColorField label="Border" value={d.borderColor} fallback="#DCE4EE" swatches={['#DCE4EE', '#1264B8', '#0B2545', '#16865B']} onChange={(borderColor) => onChange({ borderColor: borderColor || undefined })} />
          <Segmented label="Corners" value={d.borderRadius ?? 10} options={[[0, 'Square'], [4, 'Slight'], [10, 'Standard'], [18, 'Round']]} onChange={(borderRadius) => onChange({ borderRadius })} />
        </Section>
      )}
      <Section title="Size and position">
        <Segmented label="Width" value={String(d.colSpan)} options={[['auto', 'Auto'], ['4', '1/3'], ['6', '1/2'], ['8', '2/3'], ['12', 'Full']]} onChange={(colSpan) => onChange({ colSpan })} />
        <Row>
          <SelectField label="Height" value={String(d.height)} options={[['auto', 'Fit to window'], ['220', 'Compact'], ['260', 'Medium'], ['320', 'Tall'], ['380', 'Extra tall']]} onChange={(height) => onChange({ height })} />
          <SelectField label="Position" value={d.position} options={Array.from({ length: count }, (_, i) => [i + 1, i + 1])} onChange={(v) => onChange({ position: Number(v) })} />
        </Row>
      </Section>
    </>
  );
  return <EditPanel kind="Chart" title={d.title} icon={ICONS[d.chart_type] || BarChart3} problem={problem} tabs={[['builder', 'Builder', builder], ['styling', 'Styling', styling]]} {...actions} />;
};

export default ChartEditor;
