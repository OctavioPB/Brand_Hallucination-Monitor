import type { CSSProperties, ReactNode } from "react";
import { brandTokens as t } from "@/lib/brand-tokens";
import { Eyebrow } from "@/components/eyebrow";

export const textStyle: CSSProperties = {
  fontFamily: t.typography.fontBody,
  fontSize: 13,
  color: t.colors.dark,
  lineHeight: 1.6,
  margin: 0,
};

export const mutedStyle: CSSProperties = { ...textStyle, fontSize: 12, color: t.colors.mid };

export const inputStyle: CSSProperties = {
  ...textStyle,
  padding: "9px 12px",
  border: `1px solid ${t.colors.primary30}`,
  borderRadius: 8,
  backgroundColor: t.colors.white,
};

const cellStyle: CSSProperties = {
  ...textStyle,
  textAlign: "left",
  padding: "10px 12px 10px 0",
  borderBottom: `1px solid ${t.colors.primary10}`,
  verticalAlign: "top",
};

interface PanelProps {
  eyebrow: string;
  title: string;
  description?: string;
  children: ReactNode;
}

export function Panel({ eyebrow, title, description, children }: PanelProps) {
  return (
    <section style={{ ...t.card, marginBottom: 24 }}>
      <Eyebrow>{eyebrow}</Eyebrow>
      <h3
        style={{
          fontFamily: t.typography.fontDisplay,
          fontSize: 20,
          fontWeight: 300,
          color: t.colors.dark,
          margin: "4px 0 6px",
        }}
      >
        {title}
      </h3>
      {description && <p style={{ ...mutedStyle, maxWidth: 720 }}>{description}</p>}
      <div style={{ marginTop: 20 }}>{children}</div>
    </section>
  );
}

export function Table({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  return (
    <div style={{ overflowX: "auto" }}>
      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead>
          <tr>
            {head.map((label) => (
              <th key={label} scope="col" style={{ ...cellStyle, ...mutedStyle, fontWeight: 600 }}>
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((cells, i) => (
            <tr key={i}>
              {cells.map((cell, j) => (
                <td key={j} style={cellStyle}>
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface ButtonProps {
  children: ReactNode;
  onClick?: () => void;
  type?: "button" | "submit";
  disabled?: boolean;
  quiet?: boolean;
}

export function Button({ children, onClick, type = "button", disabled, quiet }: ButtonProps) {
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      style={{
        ...textStyle,
        fontSize: 12,
        fontWeight: 600,
        padding: "7px 14px",
        borderRadius: 8,
        border: `1px solid ${t.colors.primary}`,
        backgroundColor: quiet ? t.colors.white : t.colors.primary,
        color: quiet ? t.colors.primary : t.colors.white,
        cursor: disabled ? "not-allowed" : "pointer",
        opacity: disabled ? 0.5 : 1,
        whiteSpace: "nowrap",
      }}
    >
      {children}
    </button>
  );
}

export function ErrorNote({ error }: { error: Error | null }) {
  if (!error) return null;
  return (
    <p role="alert" style={{ ...textStyle, color: t.status.danger.text, marginTop: 12 }}>
      {error.message}
    </p>
  );
}

export const percent = (value: number) => `${Math.round(value * 100)}%`;
