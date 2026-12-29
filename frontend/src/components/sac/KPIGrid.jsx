const KPIGrid = ({ children, count = 6, badge = null }) => {
  return (
    <section
      className="sac-kpi-grid"
      style={{ '--kpi-cols': Math.min(7, Math.max(1, count)) }}
    >
      {badge && <span className="sac-badge sac-badge-corner" aria-hidden="true">{badge}</span>}
      {children}
    </section>
  );
};

export default KPIGrid;
