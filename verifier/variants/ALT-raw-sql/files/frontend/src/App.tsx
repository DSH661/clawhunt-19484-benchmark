import { useState } from "react";
import { api, getToken, setToken } from "./api";
import { CreateOrder } from "./components/CreateOrder";
import { Dashboard } from "./components/Dashboard";
import { OrderDetail } from "./components/OrderDetail";
import { OrdersList } from "./components/OrdersList";
import type { Order } from "./types";

// ALT implementation: after a mutation in the detail view the App bumps a
// `refreshKey` that is used as the React `key` of <OrdersList>. Changing the
// key remounts the list component, which re-runs its mount effect and
// fetches fresh data (a different mechanism from the reference solution,
// which keeps the list mounted and re-runs its effect via a prop change).
export default function App() {
  const [token, setTok] = useState<string | null>(getToken());
  const [view, setView] = useState<"list" | "create" | "dashboard">("list");
  const [selected, setSelected] = useState<Order | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const bump = () => setRefreshKey((k) => k + 1);

  const logout = () => {
    setToken(null);
    setTok(null);
    setSelected(null);
    setView("list");
  };

  if (!token) return <Login onLogin={(t) => { setToken(t); setTok(t); }} />;

  return (
    <div className="app">
      <nav>
        <span className="brand">Dispatch Desk</span>
        <button data-testid="nav-list" onClick={() => setView("list")}>
          Orders
        </button>
        <button data-testid="nav-create" onClick={() => { setSelected(null); setView("create"); }}>
          New Order
        </button>
        <button data-testid="nav-dashboard" onClick={() => { setSelected(null); setView("dashboard"); }}>
          Dashboard
        </button>
        <button data-testid="nav-logout" onClick={logout}>
          Logout
        </button>
      </nav>
      <main>
        {view === "list" && (
          <>
            <OrdersList key={refreshKey} refreshKey={0} onSelect={(o) => setSelected(o)} />
            {selected && (
              <OrderDetail
                order={selected}
                onBack={() => setSelected(null)}
                onOrderChanged={bump}
              />
            )}
          </>
        )}
        {view === "create" && (
          <CreateOrder
            onCreated={() => {
              bump();
              setView("list");
            }}
          />
        )}
        {view === "dashboard" && <Dashboard />}
      </main>
    </div>
  );
}

function Login({ onLogin }: { onLogin: (t: string) => void }) {
  const [username, setUsername] = useState("alice");
  const [password, setPassword] = useState("secret");
  const [error, setError] = useState<string | null>(null);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const r = await api.login(username, password);
      onLogin(r.token);
    } catch (err) {
      setError(String(err));
    }
  };
  return (
    <div className="login">
      <form onSubmit={submit}>
        <h1>Dispatch Desk</h1>
        <label>
          Username
          <input data-testid="login-user" value={username} onChange={(e) => setUsername(e.target.value)} />
        </label>
        <label>
          Password
          <input data-testid="login-pass" type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        {error && <p className="error">{error}</p>}
        <button data-testid="login-submit" type="submit">Sign in</button>
      </form>
    </div>
  );
}
