import { useEffect, useState } from "react";
import { api } from "../api";
import type { Warehouse } from "../types";

export function CreateOrder({ onCreated }: { onCreated: () => void }) {
  const [customerName, setCustomerName] = useState("");
  const [warehouses, setWarehouses] = useState<Warehouse[]>([]);
  const [lines, setLines] = useState([{ product_id: 1, warehouse_id: 1, quantity: 1 }]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.warehouses().then((r) => setWarehouses(r.warehouses)).catch((e) => setError(String(e)));
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await api.createOrder(customerName, lines);
      onCreated();
    } catch (err) {
      setError(String(err));
    }
  };

  const stockFor = (productId: number, whId: number): number => {
    const wh = warehouses.find((w) => w.id === whId);
    if (!wh) return 0;
    const sku = String(productId);
    // products are keyed by SKU in the warehouse stock map; ids 1..8 map to
    // SKU-1001..1008
    const key = `SKU-${1000 + productId}`;
    return wh.stock[key] ?? 0;
  };

  return (
    <section data-testid="create-order">
      <h2>New Order</h2>
      <form onSubmit={submit}>
        <label>
          Customer
          <input
            data-testid="customer-name"
            value={customerName}
            onChange={(e) => setCustomerName(e.target.value)}
            placeholder="Customer name"
          />
        </label>
        {lines.map((line, idx) => (
          <div key={idx} className="line-editor" data-testid="new-line">
            <label>
              Product
              <input
                type="number"
                min={1}
                max={8}
                data-testid="line-product"
                value={line.product_id}
                onChange={(e) =>
                  setLines((prev) => prev.map((l, i) => (i === idx ? { ...l, product_id: parseInt(e.target.value, 10) || 1 } : l)))
                }
              />
            </label>
            <label>
              Warehouse
              <input
                type="number"
                min={1}
                max={5}
                data-testid="line-warehouse"
                value={line.warehouse_id}
                onChange={(e) =>
                  setLines((prev) => prev.map((l, i) => (i === idx ? { ...l, warehouse_id: parseInt(e.target.value, 10) || 1 } : l)))
                }
              />
            </label>
            <label>
              Qty
              <input
                type="number"
                min={1}
                data-testid="line-qty-new"
                value={line.quantity}
                onChange={(e) =>
                  setLines((prev) => prev.map((l, i) => (i === idx ? { ...l, quantity: parseInt(e.target.value, 10) || 1 } : l)))
                }
              />
            </label>
            <span data-testid="line-stock">in stock: {stockFor(line.product_id, line.warehouse_id)}</span>
            <button
              type="button"
              data-testid="remove-line"
              disabled={lines.length <= 1}
              onClick={() => setLines((prev) => prev.filter((_, i) => i !== idx))}
            >
              ×
            </button>
          </div>
        ))}
        <button
          type="button"
          data-testid="add-line"
          onClick={() => setLines((prev) => [...prev, { product_id: 1, warehouse_id: 1, quantity: 1 }])}
        >
          + Add line
        </button>
        {error && <p className="error">{error}</p>}
        <button type="submit" data-testid="create-submit" disabled={!customerName.trim()}>
          Create order
        </button>
      </form>
    </section>
  );
}
