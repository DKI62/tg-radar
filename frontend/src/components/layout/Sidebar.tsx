import appIcon from "@/assets/tg-radar.png";
import { useLocale } from "@/i18n/locale";
import {
  Home,
  CircleAlert,
  Folders,
  NotebookPen,
  Layers,
  Settings,
  Sparkles,
  PanelLeftClose,
  PanelLeftOpen,
} from "lucide-react";
import { useEffect, useState } from "react";
import { useStore } from "@/app/store";
import { Button } from "@/components/ui/button";
import type { Screen } from "@/types/domain";
import {selectedForDigest} from '@/features/ai/presentation';
import { usePipeline } from "@/features/ai/pipeline-context";
export const navigation: { id: Screen; label: string; icon: typeof Home }[] = [
  { id: "overview", label: "Обзор", icon: Home },
  { id: "review", label: "На проверку", icon: CircleAlert },
  { id: "collections", label: "Коллекции", icon: Folders },
  { id: "digest", label: "Дайджест", icon: NotebookPen },
  { id: "sources", label: "Источники", icon: Layers },
  { id: "analyzer", label: "AI Control Center", icon: Sparkles },
  { id: "settings", label: "Настройки", icon: Settings },
];
export function Sidebar({
  screen,
  navigate,
}: {
  screen: Screen;
  navigate: (s: Screen) => void;
}) {
  const { t } = useLocale();
  const { state, dispatch, storage } = useStore();
  const pipeline=usePipeline();
  const sidebarItems=storage==="sqlite"&&(!state.data.demoMode||pipeline.state?.settings.showDemo===false)?state.items.filter(x=>x.isDemo===false):state.items;
  const [medium, setMedium] = useState(
    () => window.matchMedia?.("(max-width:1480px)").matches ?? false,
  );
  useEffect(() => {
    if (!window.matchMedia) return;
    const media = window.matchMedia("(max-width:1480px)");
    const changed = () => setMedium(media.matches);
    media.addEventListener("change", changed);
    return () => media.removeEventListener("change", changed);
  }, []);
  const collapsed =
    state.preferences.sidebarCollapsed ||
    (state.preferences.sidebarAuto && medium);
  return (
    <aside className={`sidebar ${collapsed ? "collapsed" : ""}`}>
      <div className="brand">
        <img src={appIcon} width={43} height={43} alt="" />
        <div className="nav-label">
          <strong>TG Radar</strong>
          <span>{t("Telegram-читатель")}</span>
        </div>
      </div>
      <div className="version nav-label">
        <span>v0.1.0</span>
        <span>
          <i className="dot" /> {storage === "sqlite" ? t("Локально") : t("Демо")}
        </span>
      </div>
      <nav aria-label={t("Главная навигация")}>
        {navigation.map(({ id, label, icon: Icon }, i) => (
          <div key={id} className={i === 5 ? "bottom-nav-start" : ""}>
            <button
              title={t(label)}
              aria-label={t(label)}
              aria-current={screen === id ? "page" : undefined}
              className={`nav-item ${screen === id ? "active" : ""}`}
              onClick={() => navigate(id)}
            >
              <Icon size={19} />
              <span className="nav-label">{t(label)}</span>
              {(id === "review" || id === "digest") && (
                <span className="count nav-label">
                  {state.data.workflowCounts?.[id] ?? sidebarItems.filter(item =>
                    !item.processed && (id === "review" ? item.reviewStatus === "needs_review" : selectedForDigest(item))).length}
                </span>
              )}
            </button>
          </div>
        ))}
      </nav>
      <div className="sidebar-foot">
        <Button
          variant="ghost"
          size="icon"
          aria-label={collapsed ? t("Развернуть меню") : t("Свернуть меню")}
          onClick={() =>
            dispatch({
              type: "prefs",
              patch: { sidebarCollapsed: !collapsed, sidebarAuto: false },
            })
          }
        >
          {collapsed ? (
            <PanelLeftOpen size={17} />
          ) : (
            <PanelLeftClose size={17} />
          )}
        </Button>
      </div>
    </aside>
  );
}
