const navigation = ["Overview", "Calendar", "Create post", "Published", "Drafts", "Media library"];

function MetricCard({ label, value, hint }: { label: string; value: string; hint: string }) {
  return <div className="rounded-2xl border border-[var(--border)] bg-white p-5 shadow-sm">
    <p className="text-sm text-[var(--muted)]">{label}</p>
    <p className="mt-3 text-3xl font-semibold tracking-tight">{value}</p>
    <p className="mt-2 text-xs text-[var(--muted)]">{hint}</p>
  </div>;
}

export default function Home() {
  return <main className="min-h-screen md:flex">
    <aside className="w-full border-b border-[var(--border)] bg-white p-5 md:min-h-screen md:w-64 md:border-b-0 md:border-r">
      <div className="flex items-center gap-3">
        <div className="grid size-10 place-items-center rounded-xl bg-[var(--accent)] text-lg font-bold text-white">A</div>
        <div><p className="font-semibold tracking-tight">ANITHIUM</p><p className="text-xs text-[var(--muted)]">SOCIAL</p></div>
      </div>
      <p className="mb-3 mt-10 text-[10px] font-semibold uppercase tracking-[0.18em] text-[var(--muted)]">Workspace</p>
      <nav className="grid gap-1">{navigation.map((item, index) =>
        <div key={item} className={`rounded-xl px-3 py-2.5 text-sm ${index === 0 ? "bg-violet-50 font-semibold text-violet-700" : "text-slate-600"}`}>{item}</div>
      )}</nav>
      <p className="mb-3 mt-9 text-[10px] font-semibold uppercase tracking-[0.18em] text-[var(--muted)]">Channels</p>
      <div className="space-y-3 text-sm">
        <p className="flex items-center gap-2"><span className="size-2 rounded-full bg-fuchsia-500" /> Instagram <span className="ml-auto text-xs text-amber-600">Next</span></p>
        <p className="text-slate-400">Facebook · Later</p><p className="text-slate-400">LinkedIn · Later</p><p className="text-slate-400">X · Later</p>
      </div>
    </aside>
    <section className="min-w-0 flex-1 p-5 md:p-9">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div><p className="text-sm text-[var(--muted)]">Your workspace</p><h1 className="mt-1 text-2xl font-semibold tracking-tight md:text-3xl">Good to see you.</h1><p className="mt-2 text-sm text-[var(--muted)]">Your social publishing workspace, all in one place.</p></div>
        <span className="rounded-full border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-700">Setup in progress</span>
      </header>
      <div className="mt-8 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Published posts" value="—" hint="Publishing is not connected" />
        <MetricCard label="Scheduled" value="—" hint="Upcoming content" />
        <MetricCard label="Connected channels" value="0" hint="Connect Instagram to begin" />
        <MetricCard label="Failed posts" value="—" hint="No publishing jobs yet" />
      </div>
      <div className="mt-7 grid gap-5 xl:grid-cols-[1.5fr_1fr]">
        <div className="rounded-2xl border border-[var(--border)] bg-white p-6 shadow-sm">
          <h2 className="font-semibold">Get started</h2><p className="mt-1 text-sm text-[var(--muted)]">Your first setup milestones.</p>
          <div className="mt-6 space-y-4">
            {[
              ["01", "Configure your local environment", "Start the application with Docker Compose."],
              ["02", "Connect an Instagram professional account", "Meta developer credentials and permissions are required."],
              ["03", "Create your first scheduled post", "Composer and scheduling are planned next."]
            ].map(([number, title, description]) => <div key={number} className="flex gap-4 rounded-xl border border-slate-100 p-4">
              <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-slate-100 text-xs font-semibold text-slate-600">{number}</span>
              <div><p className="text-sm font-medium">{title}</p><p className="mt-1 text-xs leading-5 text-[var(--muted)]">{description}</p></div>
            </div>)}
          </div>
        </div>
        <div className="rounded-2xl border border-[var(--border)] bg-white p-6 shadow-sm">
          <h2 className="font-semibold">Channel connections</h2><p className="mt-1 text-sm text-[var(--muted)]">Your connected social accounts.</p>
          <div className="mt-6 rounded-xl border border-dashed border-slate-200 p-5 text-center">
            <div className="mx-auto grid size-11 place-items-center rounded-xl bg-fuchsia-50 text-xl">◎</div>
            <p className="mt-3 text-sm font-medium">Instagram is up first</p>
            <p className="mt-1 text-xs leading-5 text-[var(--muted)]">Account connection will be enabled after Meta OAuth is implemented.</p>
            <span className="mt-4 inline-flex rounded-full bg-slate-100 px-3 py-1 text-xs text-slate-500">Not connected</span>
          </div>
        </div>
      </div>
      <p className="mt-8 text-center text-xs text-slate-400">Anithium Social · Built for your workflow</p>
    </section>
  </main>;
}
