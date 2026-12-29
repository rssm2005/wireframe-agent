const KPIGrid = ({ children, count = 6 }) => {
  return (
    <section
      className="sac-kpi-grid"
      // Six cards do not fit side by side on a narrow or zoomed-in window: two rows of three.
      style={{ '--kpi-cols': Math.min(7, Math.max(1, count)), '--kpi-cols-narrow': count > 5 ? Math.ceil(count / 2) : Math.max(1, count) }}
    >
      {children}
    </section>
  );
};

export default KPIGrid;
