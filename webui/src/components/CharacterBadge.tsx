import React from "react";
import type { CharacterBadgeData } from "../api";

interface Props {
  badge?: CharacterBadgeData | null;
  name: string;
  size?: "sm" | "md" | "lg";
  className?: string;
}

const SIZE_CLASSES: Record<"sm" | "md" | "lg", string> = {
  sm: "w-8 h-8 text-xs",
  md: "w-10 h-10 text-sm",
  lg: "w-16 h-16 text-xl",
};

export const CharacterBadge: React.FC<Props> = ({
  badge,
  name,
  size = "md",
  className = "",
}) => {
  const imageUrl = badge?.image_data_url || "";
  const scale = Number(badge?.badge?.scale ?? 1.0) || 1.0;
  const offsetX = Number(badge?.badge?.offset_x ?? 0.0) || 0.0;
  const offsetY = Number(badge?.badge?.offset_y ?? 0.0) || 0.0;

  return (
    <div
      className={`relative rounded-full shrink-0 overflow-hidden select-none ${SIZE_CLASSES[size]} ${className}`}
      style={{
        boxShadow: "0 4px 14px var(--accent-soft), 0 0 0 2px var(--accent-border)",
        background: imageUrl
          ? "var(--bg-soft)"
          : "linear-gradient(135deg, var(--accent), var(--accent-2))",
      }}
      title={name}
    >
      {imageUrl ? (
        <img
          src={imageUrl}
          alt={name}
          draggable={false}
          className="w-full h-full object-cover pointer-events-none"
          style={{
            transform: `translate(${offsetX * 50}%, ${offsetY * 50}%) scale(${Math.max(0.5, Math.min(3, scale))})`,
            transformOrigin: "center center",
          }}
        />
      ) : (
        <div
          className="w-full h-full flex items-center justify-center font-bold"
          style={{ color: "var(--accent-fg)" }}
        >
          {(name || "S").slice(0, 1).toUpperCase()}
        </div>
      )}
    </div>
  );
};
