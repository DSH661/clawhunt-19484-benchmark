export interface OrderItem {
  id: number;
  product_id: number;
  sku: string;
  product_name: string;
  warehouse_id: number;
  warehouse_code: string;
  quantity: number;
  unit_price_cents: number;
  line_total: number;
}

export interface Order {
  id: number;
  customer_name: string;
  status: "pending" | "allocated" | "shipped" | "delivered" | "cancelled";
  created_at: string;
  items: OrderItem[];
  total: number;
  total_cents: number;
}

export interface OrdersPage {
  total: number;
  page: number;
  page_size: number;
  orders: Order[];
}

export interface Warehouse {
  id: number;
  code: string;
  name: string;
  region: string;
  stock: Record<string, number>;
}

export interface Dashboard {
  orders_by_status: Record<string, number>;
  orders_total: number;
  today_orders: number;
  today_value: number;
  low_stock: { warehouse_code: string; sku: string; quantity: number }[];
}
