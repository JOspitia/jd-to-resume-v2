# Frontend UX templates

Copy, rename, and adapt. Every shape below matches a component that exists in `frontend/src/components/`.

## 1. Section — the main-flow step

```tsx
import type { ReactNode } from "react";
import { Badge } from "./ui/Badge";
import { Card } from "./ui/Card";

type SectionProps = {
  number: number;
  title: string;
  action?: ReactNode;
  children: ReactNode;
  bare?: boolean;
  tone?: "default" | "muted";
};

export function Section({ number, title, action, children, bare = false, tone = "default" }: SectionProps) {
  return (
    <section className="flex flex-col gap-3" aria-labelledby={`section-${number}-title`}>
      <header className="flex items-center gap-2">
        <Badge>{number}</Badge>
        <h2 id={`section-${number}-title`} className="text-sm font-semibold">
          {title}
        </h2>
        {action}
      </header>
      {bare ? children : <Card tone={tone}>{children}</Card>}
    </section>
  );
}
```

Presentational by contract: the component renders what it receives and holds no business logic.

## 2. ActionBar — exactly one action

```tsx
export function ActionBar({ onGenerate, disabled, busy }: Props) {
  return (
    <div className="fixed bottom-0 inset-x-0 z-40 border-t bg-background/95 backdrop-blur">
      <div className="mx-auto flex max-w-3xl justify-end px-4 py-3">
        <button type="button" onClick={onGenerate} disabled={disabled || busy}>
          {busy ? "Generando…" : "Generar CV"}
        </button>
      </div>
    </div>
  );
}
```

The page that hosts it reserves `pb-44`, so the bar never covers the last interactive element.

## 3. AdvancedOptions — collapsible with persisted state

```tsx
const STORAGE_KEY = "jd-to-resume.advanced-options";

export function AdvancedOptions({ children }: Props) {
  const [open, setOpen] = useState(() => {
    const stored = localStorage.getItem(STORAGE_KEY);
    return stored === null ? true : stored === "1";
  });

  const toggle = () => {
    setOpen((previous) => {
      localStorage.setItem(STORAGE_KEY, previous ? "0" : "1");
      return !previous;
    });
  };

  return (
    <div>
      <button
        type="button"
        onClick={toggle}
        aria-expanded={open}
        aria-controls="advanced-collapsible-body"
      >
        {open ? "Ocultar" : "Mostrar"}
      </button>
      <div id="advanced-collapsible-body" hidden={!open}>
        {children}
      </div>
    </div>
  );
}
```

The first visit opens the group: the stored value is absent, not "0".

## 4. Drop zone — the upload widget

```tsx
export function DropZone({ onFile, hint }: Props) {
  const [over, setOver] = useState(false);

  return (
    <div
      onDragOver={(event) => {
        event.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(event) => {
        event.preventDefault();
        setOver(false);
        const file = event.dataTransfer.files?.[0];
        if (file) onFile(file);
      }}
      className={`border-2 border-dashed min-h-[220px] ${over ? "border-foreground" : "border-muted"}`}
    >
      <p>{hint}</p>
    </div>
  );
}
```

Optional uploads never fail the main flow: when validation fails, degrade to "absent" instead of aborting the deliverable.

## 5. Object URL hygiene

```ts
useEffect(() => {
  return () => {
    if (photoPreview) URL.revokeObjectURL(photoPreview);
  };
}, [photoPreview]);
```

Revoke on replace and on unmount, and never revoke the same URL twice.

## 6. Commands

```powershell
cd frontend
./node_modules/.bin/tsc --noEmit --project tsconfig.json
npm run lint
```

There is no frontend test runner: `frontend/package.json` has no test script, so a frontend change is verified with the type check and the lint.
