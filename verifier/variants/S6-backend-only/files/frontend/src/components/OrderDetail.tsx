import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { Order } from "../types";

const TRANSITIONS: Record<string, string[]> = {
  pending: ["allocated", "cancelled"],
  allocated: ["shipped", "cancelled"],
  shipped: ["delivered"],
  delivered: [],
  cancelled: [],
};

export function OrderDetail({
  order,
  onBack,
  onOrderChanged,
}: {
  order: Order;
  onBack: () => void;
  onOrderChanged: () => void;
}) {
  const [current, setCurrent] = useState<Order>(order);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  const doTransition = async (status: string) => {
    setError(null);
    try {
      const updated = await api.transitionOrder(current.id, status);
      setCurrent(updated);
      onOrderChanged();
    } catch (e) {
      setError(String(e));
    }
  };

  // DEFECT B6: `saveQuantities` is created once with an empty dependency
  // list, so it permanently closes over the `items` array captured at the
  // FIRST render. Later quantity edits update the visible state, but every
  // save sends the original quantities and the edits are silently lost.
  const [items, setItems] = useState(order.items);
  const saveQuantities = useCallback(async () => {
    setError(null);
    setSaved(null);
    try {
      for (const item of items) {
        await api.updateItemQuantity(current.id, item.id, item.quantity);
      }
      const refreshed = await api.getOrder(current.id);
      setCurrent(refreshed);
      setItems(refreshed.items);
      setSaved("Quantities saved");
    } catch (e) {
      setError(String(e));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    setCurrent(order);
    setItems(order.items);
  }, [order]);

  const next = TRANSITIONS[current.status] ?? [];

  return (
    <section data-testid="order-detail">
      <button data-testid="back-to-list" onClick={onBack}>
        ← Back to list
      </button>
      <h2>
        Order #{current.id} — {current.customer_name}
      </h2>
      <p data-testid="detail-status">Status: {current.status}</p>
      <div className="transitions">
        {next.map((s) => (
          <button key={s} data-testid={`transition-${s}`} onClick={() => doTransition(s)}>
            Mark {s}
          </button>
        ))}
      </div>
      <table>
        <thead>
          <tr>
            <th>SKU</th>
            <th>Product</th>
            <th>Warehouse</th>
            <th>Unit price</th>
            <th>Qty</th>
            <th>Line total</th>
          </tr>
        </thead>
        <tbody>
          {items.map((it, idx) => (
            <tr key={it.id} data-testid="line-item">
              <td>{it.sku}</td>
              <td>{it.product_name}</td>
              <td>{it.warehouse_code}</td>
              <td>${(it.unit_price_cents / 100).toFixed(2)}</td>
              <td>
                <input
                  type="number"
                  min={1}
                  data-testid="line-qty"
                  value={it.quantity}
                  onChange={(e) => {
                    const qty = parseInt(e.target.value, 10) || 1;
                    setItems((prev) => prev.map((p, i) => (i === idx ? { ...p, quantity: qty } : p)));
                  }}
                />
              </td>
              <td>${it.line_total.toFixed(2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <button data-testid="save-quantities" onClick={saveQuantities}>
        Save quantities
      </button>
      {saved && <p data-testid="save-confirmation">{saved}</p>}
      {error && <p className="error">{error}</p>}
    </section>
  );
}
