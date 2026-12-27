import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { Order } from "../types";

const TRANSITIONS: Record<string, string[]> = {
  pending: ["allocated", "cancelled"],
  allocated: ["shipped", "cancelled"],
  shipped: ["delivered"],
  delivered: [],
  cancelled: [],
};

// ALT implementation of the B6 fix: the save handler keeps a ref that always
// points at the latest edited items (instead of re-creating the callback on
// every change), and reads the ref at click time.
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
  const [items, setItems] = useState(order.items);
  const itemsRef = useRef(order.items);
  const orderIdRef = useRef(order.id);
  orderIdRef.current = order.id;

  useEffect(() => {
    itemsRef.current = items;
  }, [items]);

  useEffect(() => {
    setCurrent(order);
    setItems(order.items);
    itemsRef.current = order.items;
  }, [order]);

  const doTransition = async (status: string) => {
    setError(null);
    try {
      const updated = await api.transitionOrder(orderIdRef.current, status);
      setCurrent(updated);
      onOrderChanged();
    } catch (e) {
      setError(String(e));
    }
  };

  const saveQuantities = useCallback(async () => {
    setError(null);
    setSaved(null);
    try {
      const oid = orderIdRef.current;
      for (const item of itemsRef.current) {
        await api.updateItemQuantity(oid, item.id, item.quantity);
      }
      const refreshed = await api.getOrder(oid);
      setCurrent(refreshed);
      setItems(refreshed.items);
      itemsRef.current = refreshed.items;
      onOrderChanged();
      setSaved("Quantities saved");
    } catch (e) {
      setError(String(e));
    }
  }, [onOrderChanged]);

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
