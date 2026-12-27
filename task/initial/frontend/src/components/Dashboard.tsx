import { useEffect, useState } from "react";
import { api } from "../api";
import type { Dashboard as DashboardData } from "../types";

export function Dashboard() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.dashboard().then(setData).catch((e) => setError(String(e)));
  }, []);

  if (error) return <p className="error">{error}</p>;
  if (!data) return <p>Loading…</p>;

  const byStatus = Object.entries(data.orders_by_status);

  return (
    <section data-testid="dashboard">
      <h2>Dashboard</h2>
      <div className="cards">
        <div className="card" data-testid="card-total">
          <span>Total orders</span>
          <strong>{data.orders_total}</strong>
        </div>
        <div className="card" data-testid="card-today">
          <span>Orders today</span>
          <strong>{data.today_orders}</strong>
        </div>
        <div className="card" data-testid="card-today-value">
          <span>Value today</span>
          <strong>${data.today_value.toFixed(2)}</strong>
        </div>
      </div>
      <h3>Orders by status</h3>
      <ul>
        {byStatus.map(([s, n]) => (
          <li key={s}>
            {s}: {n}
          </li>
        ))}
      </ul>
      <h3>Low stock</h3>
      <ul>
        {data.low_stock.map((r, i) => (
          <li key={i} data-testid="low-stock-row">
            {r.warehouse_code} / {r.sku}: {r.quantity}
          </li>
        ))}
      </ul>
    </section>
  );
}
