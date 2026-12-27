import { useEffect, useState } from "react";
import { api } from "../api";
import type { Order } from "../types";

export function OrdersList({
  onSelect,
  refreshKey,
}: {
  onSelect: (o: Order) => void;
  refreshKey: number;
}) {
  const [orders, setOrders] = useState<Order[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .listOrders(page, 20, status || undefined)
      .then((res) => {
        if (!alive) return;
        setOrders(res.orders);
        setTotal(res.total);
      })
      .catch((e) => alive && setError(String(e)));
    return () => {
      alive = false;
    };
  }, [page, status, refreshKey]);

  const pages = Math.max(1, Math.ceil(total / 20));

  return (
    <section data-testid="orders-list">
      <div className="toolbar">
        <h2>Orders</h2>
        <select
          data-testid="status-filter"
          value={status}
          onChange={(e) => {
            setStatus(e.target.value);
            setPage(1);
          }}
        >
          <option value="">All statuses</option>
          <option value="pending">Pending</option>
          <option value="allocated">Allocated</option>
          <option value="shipped">Shipped</option>
          <option value="delivered">Delivered</option>
          <option value="cancelled">Cancelled</option>
        </select>
      </div>
      {error && <p className="error">{error}</p>}
      <table>
        <thead>
          <tr>
            <th>ID</th>
            <th>Customer</th>
            <th>Status</th>
            <th>Total</th>
            <th>Created</th>
          </tr>
        </thead>
        <tbody>
          {orders.map((o) => (
            <tr
              key={o.id}
              data-testid="order-row"
              data-order-id={o.id}
              data-status={o.status}
              onClick={() => onSelect(o)}
            >
              <td>#{o.id}</td>
              <td>{o.customer_name}</td>
              <td data-testid="row-status">{o.status}</td>
              <td>${o.total.toFixed(2)}</td>
              <td>{new Date(o.created_at).toLocaleString()}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="pager">
        <button
          data-testid="prev-page"
          disabled={page <= 1}
          onClick={() => setPage((p) => Math.max(1, p - 1))}
        >
          Prev
        </button>
        <span>
          Page {page} / {pages} ({total} orders)
        </span>
        <button
          data-testid="next-page"
          disabled={page >= pages}
          onClick={() => setPage((p) => Math.min(pages, p + 1))}
        >
          Next
        </button>
      </div>
    </section>
  );
}
