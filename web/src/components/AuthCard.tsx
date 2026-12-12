import Brand from "./Brand";

export default function AuthCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="narrow">
      <p className="topbar-plain"><Brand /></p>
      <div className="card">
        <h1>{title}</h1>
        {children}
      </div>
    </div>
  );
}
