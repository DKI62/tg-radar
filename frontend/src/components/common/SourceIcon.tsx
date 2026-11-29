import { GitFork, Send, Rss, FileCode2, FlaskConical } from "lucide-react";
import type { Discovery } from "@/types/domain";
export function SourceIcon({
  type,
  small = false,
}: {
  type: Discovery["sourceType"];
  small?: boolean;
}) {
  const Icon = {
    GitHub: GitFork,
    Telegram: Send,
    RSS: Rss,
    Website: FlaskConical,
    PyPI: FileCode2,
  }[type];
  return (
    <span
      className={`source-icon source-${type.toLowerCase()} ${small ? "small" : ""}`}
    >
      <Icon size={small ? 16 : 25} />
    </span>
  );
}
