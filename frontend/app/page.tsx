export const dynamic = "force-dynamic";

const services = {
  postgres: ["PostgreSQL", "Relational database"],
  qdrant: ["Qdrant", "Vector database"],
  redis: ["Redis", "Message broker"],
  minio: ["MinIO", "Object storage"],
} as const;

type Status = Record<keyof typeof services, boolean>;

async function readStatus(): Promise<Status | null> {
  try {
    const api = process.env.API_BASE_URL ?? "http://127.0.0.1:8000";
    const response = await fetch(new URL("/api/v1/health/ready", api), {
      cache: "no-store",
      signal: AbortSignal.timeout(12000),
    });
    if (![200, 503].includes(response.status)) return null;
    const data = await response.json();
    if (!Object.keys(services).every((key) => typeof data?.services?.[key] === "boolean"))
      return null;
    return data.services;
  } catch {
    return null;
  }
}

export default async function Home() {
  const status = await readStatus();
  const connected = status && Object.values(status).filter(Boolean).length;
  return (
    <>
      <header>
        <div className="brand">
          <span aria-hidden="true" className="mark">
            D
          </span>
          DocuMind AI
        </div>
      </header>
      <main className="mx-auto max-w-3xl px-6 py-16">
        <h1>System health</h1>
        <section aria-label="Infrastructure connectivity">
          <div className="summary">
            <h2>Infrastructure</h2>
            <span role="status">
              {status ? connected + " of 4 connected" : "API unavailable"}
            </span>
          </div>
          <ul>
            {(Object.keys(services) as (keyof Status)[]).map((key) => (
              <li key={key}>
                <div>
                  <strong>{services[key][0]}</strong>
                  <small>{services[key][1]}</small>
                </div>
                <span className="state" data-up={status?.[key]}>
                  {status ? (status[key] ? "Connected" : "Unavailable") : "Unknown"}
                </span>
              </li>
            ))}
          </ul>
        </section>
        <form action="/" method="get">
          <button className="refresh" type="submit">
            Refresh status
          </button>
        </form>
      </main>
    </>
  );
}
