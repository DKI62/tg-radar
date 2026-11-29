import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { Search, Play, Sparkles, Clock3, X, ArrowLeft } from "lucide-react";
import { ToastHost } from "@/components/common/Toasts";
import { useStore } from "./store";
import { LocaleProvider, useLocale } from "@/i18n/locale";
import { Sidebar, navigation } from "@/components/layout/Sidebar";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/dialog";
import { Menu, MenuItem } from "@/components/ui/menu";
import { DiscoveryList } from "@/features/discoveries/DiscoveryList";
import { Reader } from "@/features/reader/Reader";
import { Digest } from "@/features/digest/Digest";
import { ScanDialog } from "@/features/scanning/ScanDialog";
import { RealScanDialog } from "@/features/scanning/RealScanDialog";
import {CollectionDialog} from '@/features/scanning/CollectionDialog';
import type { SourceScanRequest } from "@/bridge/data";
import { Settings } from "@/features/settings/Settings";
import { ScreenHelp, Welcome } from "@/features/settings/Welcome";
import { AIProvider } from "@/features/ai/AIProvider";
import { PipelineProvider } from "@/features/ai/PipelineProvider";
import { usePipeline } from "@/features/ai/pipeline-context";
import { ActivityIndicator } from "@/features/ai/ActivityIndicator";
import { Sources } from "@/features/sources/Sources";
import { Collections } from "@/features/discoveries/Collections";
import type { CollectionRecord } from "@/bridge/data";
import { collections } from "@/data/demo";
import type { CollectionId, Screen } from "@/types/domain";
export function App() {
  const { state } = useStore();
  const language = state.preferences.language === "en" ? "en" : "ru";
  return <LocaleProvider language={language}><AIProvider><PipelineProvider><AppContent /></PipelineProvider></AIProvider></LocaleProvider>;
}
function AppContent() {
  const { language, t } = useLocale();
  const pipeline=usePipeline();
  const { state, dispatch, storage, saving, error, refreshData, collectionPage } = useStore();
  const [analysisTarget,setAnalysisTarget]=useState<{id:string;nonce:number}|null>(null);
  const [articleTarget,setArticleTarget]=useState<{id:string;nonce:number}|null>(null);
  const [aiLanding, setAiLanding] = useState({ queue: false, revision: 0 });
  const [settingsEntry, setSettingsEntry] = useState({ interests: false, revision: 0 });
  const [welcomeOpen, setWelcomeOpen] = useState(state.preferences.welcomeStep === "start");
  const welcomeStep = state.preferences.welcomeStep ?? "done";
  const setWelcomeStep = (step: typeof welcomeStep) => dispatch({ type: "prefs", patch: { welcomeStep: step } });
  const [screen, setScreen] = useState<Screen>("overview");
  const [selected, setSelected] = useState("demo-001");
  const [query, setQuery] = useState("");
  const [command, setCommand] = useState(false);
  const [commandQuery, setCommandQuery] = useState("");
  const [focus, setFocus] = useState(false);
  const [mobileReader, setMobileReader] = useState(false);
  const [collection, setCollection] = useState<CollectionId | null>(null);
  const [scan, setScan] = useState(false);
  const [collectOpen,setCollectOpen]=useState(false);
  const [scanRun, setScanRun] = useState(0);
  const [lastScan, setLastScan] = useState(false);
  const lastRealScan = state.data.scanHistory.find((x) => x.kind === "real");
  const scanStatuses: Record<string, string> = {
    running: "Выполняется",
    completed: "Завершена",
    partial: "Частично",
    cancelled: "Отменена",
    error: "Ошибка",
    interrupted: "Прервана",
  };
  const [realScan, setRealScan] = useState<SourceScanRequest | null>(null);
  const startReal = (request: Omit<SourceScanRequest, "runId"> = {}) =>
    setRealScan({ ...request, runId: crypto.randomUUID() });
  const splitRef = useRef<HTMLDivElement>(null);
  const navigate = useCallback((s: Screen, openQueue = false) => {
    setScreen(s);
    if (s === "settings") setSettingsEntry(current => ({ interests: false, revision: current.revision + 1 }));
    if (s === "analyzer") setAiLanding(previous => ({ queue: openQueue, revision: previous.revision + 1 }));
    setFocus(false);
    setMobileReader(false);
    setQuery("");
    setCollection(null);
  }, []);
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCommand((x) => !x);
      }
      if (
        e.key === "Escape" &&
        !e.defaultPrevented &&
        !document.querySelector(
          '[role="dialog"], [role="menu"], [role="listbox"]',
        )
      ) {
        setFocus(false);
        setMobileReader(false);
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);
  const choose = (id: string) => {
    setSelected(id);
    setMobileReader(true);
  };
  const openAnalysis=async(id:string)=>{
    try { await refreshData?.(id); navigate("overview");choose(id);setAnalysisTarget({id,nonce:Date.now()}); }
    catch { dispatch({type:"message",kind:"error",message:"Не удалось открыть публикацию очереди."}); }
  };
  const chooseCollection = (id: CollectionId) => {
    navigate("collections");
    setCollection(id);
  };
  const startScan = () => {
    setScanRun((x) => x + 1);
    setScan(true);
  };
  const hideDemo = storage === "sqlite" && (!state.data.demoMode || pipeline.state?.settings.showDemo === false);
  const workspaceItems = hideDemo ? state.items.filter(item => item.isDemo === false) : state.items;
  const savedCollections: CollectionRecord[] = state.data.collections ?? collections;
  const collectionRows = savedCollections.map(row => ({
    ...row,
    realCount: row.realCount === undefined
      ? workspaceItems.filter(item => item.collections.includes(row.id)).length
      : row.realCount + (hideDemo ? 0 : row.demoCount ?? 0),
  }));
  const activeCollection = screen === "collections" ? collectionRows.find(row => row.id === collection) : undefined;
  const workspace = screen === "overview" || screen === "review" || !!activeCollection;
  const items = screen === "review" ? workspaceItems.filter(item => !item.processed && item.reviewStatus === "needs_review")
    : activeCollection ? workspaceItems.filter(item => item.collections.includes(activeCollection.id)) : workspaceItems;
  const item = items.find(item => item.id === selected) ?? items[0];
  const title = activeCollection?.name ?? t(screen === "review" ? "На проверку" : "Обзор");
  const collectionOffset = useRef({ id: "", value: 0, count: 0 });
  const loadCollection = activeCollection && collectionPage ? async () => {
    const { id, realCount: count } = activeCollection;
    const cursor = collectionOffset.current;
    const offset = cursor.id === id && cursor.count === count ? cursor.value : 0;
    collectionOffset.current = { id, count, value: await collectionPage(id, offset) };
  } : undefined;
  return (
    <div
      className={`app ${state.preferences.reducedMotion ? "reduced-motion" : ""} ${focus ? "reading-mode" : ""}`}
    >
      <Sidebar screen={screen} navigate={navigate} />
      <div className="app-main">
        {state.data.offlineDemo && <div className="offline-demo-label" role="status">
          {t("Офлайн-демо · демонстрационные данные. Подключения доступны в основном профиле.")}</div>}
        <header className="topbar">
          <button className="global-search" onClick={() => setCommand(true)}>
            <Search size={18} />
            <span>{t("Поиск по технологиям, статьям и источникам…")}</span>
            <kbd>Ctrl + K</kbd>
          </button>
          {storage === "sqlite" && <ScreenHelp screen={screen} reader={!!item && workspace} />}
          <div className="topbar-status">
            <Clock3 size={18} />
            <span>
              {t("Последняя проверка")}<small>
                {lastRealScan
                  ? `${t(scanStatuses[lastRealScan.status] ?? lastRealScan.status)}${t(" · новых ")}${lastRealScan.new_count.toLocaleString(language)}`
                  : lastScan
                    ? t("Демо завершено · 12 материалов")
                    : t("Ещё не проводилась")}
              </small>
            </span>
          </div>
          {storage!=="sqlite"&&<div className="ai-mode">
            <Sparkles size={18} />
            <span>
              {state.preferences.rulesOnly
                ? t("Локальные правила")
                : {
                    rules: "Rules Only",
                    ollama: "Ollama Local",
                    openrouter: "OpenRouter Free",
                  }[state.preferences.provider]}
              <small>
                {t("Демонстрационный режим")}</small>
            </span>
          </div>}
          {storage==="sqlite"&&pipeline.state&&<Button className="pipeline-launch" onClick={()=>navigate("sources")}>{t("К источникам")}</Button>}
          {storage==='sqlite'?<ActivityIndicator onQueue={()=>navigate("analyzer", true)}/>:<Button
            variant="default"
            onClick={startScan}
          >
            <Play size={16} fill="currentColor" />
            <span>
              {t("Запустить проверку")}</span>
          </Button>}
          <Menu label={t("Меню приложения")}>
            {(storage==='browser'||state.data.demoMode)&&<MenuItem onSelect={startScan}>{t("Демо-проверка")}</MenuItem>}
            <MenuItem onSelect={() => navigate("settings")}>{t("Настройки")}</MenuItem>
            <MenuItem onSelect={() => navigate("analyzer")}>
              AI Control Center
            </MenuItem>
            <MenuItem
              onSelect={() =>
                dispatch({
                  type: "message",
                  message:
                    "TG Radar · локальный Telegram-читатель",
                })
              }
            >
              {t("О приложении")}</MenuItem>
          </Menu>
        </header>
        {screen === "collections" && !activeCollection ? (
          <Collections rows={collectionRows} open={chooseCollection} />
        ) : screen === 'review' && (state.data.workflowCounts?.review ?? items.filter(x=>!x.processed).length) === 0 ? (
          <main className="page-scroll review-empty-screen"><h1>{t("На проверку")}</h1><section className="review-empty"><svg className="review-radar" viewBox="0 0 112 112" fill="none" aria-hidden="true"><circle cx="56" cy="56" r="45"/><path d="M22 56a34 34 0 1 0 34-34"/><path d="M34 56a22 22 0 1 0 22-22"/><circle className="review-radar-center" cx="56" cy="56" r="13"/><path className="review-radar-check" d="m50 56 4 4 8-9"/></svg><h2>{t("Всё разобрано")}</h2><p>{t("Сейчас нет публикаций, требующих вашего решения. Новые материалы появятся здесь, когда потребуется ручная проверка.")}</p><Button variant="default" onClick={()=>navigate('overview')}>{t("К обзору")}</Button></section></main>
        ) : workspace ? (
          <div
            ref={splitRef}
            className={`workspace-body ${focus ? "focus-body" : ""}`}
            style={
              { "--split": `${state.preferences.split}%` } as CSSProperties
            }
          >
            <div className={`workspace-header ${focus ? "hidden" : ""}`}>
              <div className="workspace-title">
                {activeCollection && <Button variant="ghost" size="icon" aria-label={t("К списку коллекций")} onClick={() => navigate("collections")}><ArrowLeft size={19}/></Button>}
                <div className="product-workspace-title">
                  <h1>{title}</h1>
                  {activeCollection && <small>{activeCollection.realCount} {t("публикаций")}</small>}
                </div>
              </div>
              <div className="inline-search">
                <Search size={15} />
                <input
                  aria-label={
                    screen === "collections"
                      ? t("Поиск в коллекции")
                      : t("Поиск находок")
                  }
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder={t("Поиск в списке…")}
                />
                {query && (
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={t("Очистить поиск")}
                    onClick={() => setQuery("")}
                  >
                    <X size={14} />
                  </Button>
                )}
              </div>
            </div>
            <div
              className={`split-workspace ${focus ? "focus-layout" : ""} ${mobileReader ? "show-reader" : ""}`}
              style={
                { "--split": `${state.preferences.split}%` } as CSSProperties
              }
            >
              <DiscoveryList
                key={`${screen}-${collection}`}
                items={items}
                selected={item?.id || selected}
                onSelect={choose}
                query={query}
                setQuery={setQuery}
                review={screen === "review"}
                collection={activeCollection?.id}
                collectionCount={activeCollection?.realCount}
                loadCollection={loadCollection}
              />
              <div
                className="pane-resizer"
                role="separator"
                tabIndex={0}
                aria-label={t("Изменить ширину панелей")}
                aria-orientation="vertical"
                aria-valuenow={Math.round(state.preferences.split)}
                aria-valuemin={40}
                aria-valuemax={66}
                onKeyDown={(e) => {
                  if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
                    e.preventDefault();
                    dispatch({
                      type: "prefs",
                      patch: {
                        split: Math.max(
                          40,
                          Math.min(
                            66,
                            state.preferences.split +
                              (e.key === "ArrowRight" ? 2 : -2),
                          ),
                        ),
                      },
                    });
                  }
                }}
                onPointerDown={(e) => {
                  e.currentTarget.setPointerCapture(e.pointerId);
                }}
                onPointerMove={(e) => {
                  if (
                    !e.currentTarget.hasPointerCapture(e.pointerId) ||
                    !splitRef.current
                  )
                    return;
                  const r = splitRef.current.getBoundingClientRect();
                  dispatch({
                    type: "prefs",
                    patch: {
                      split: Math.max(
                        40,
                        Math.min(66, ((e.clientX - r.left) / r.width) * 100),
                      ),
                    },
                  });
                }}
                onPointerUp={(e) =>
                  e.currentTarget.releasePointerCapture(e.pointerId)
                }
              >
                <span />
              </div>
              {item ? (
                <Reader
                  key={item.id}
                  item={item}
                  focus={focus}
                  setFocus={setFocus}
                  onBack={() => setMobileReader(false)}
                  analysisRequest={analysisTarget?.id===item.id?analysisTarget.nonce:0}
                  articleRequest={articleTarget?.id===item.id?articleTarget.nonce:0}
                  onQueue={()=>navigate("analyzer", true)}
                />
              ) : (
                <div className="empty-state">{t("Выберите материал в списке")}</div>
              )}
            </div>
          </div>
        ) : screen === "digest" ? (
          <Digest onRead={id=>{navigate('overview');choose(id);setArticleTarget({id,nonce:Date.now()});}}/>
        ) : screen === "sources" ? (
          <Sources onScan={startReal} onCollect={()=>setCollectOpen(true)} />
        ) : (
          <Settings key={screen === "analyzer" ? "ai-" + aiLanding.revision : "settings-" + settingsEntry.revision}
            initialTab={settingsEntry.interests ? "Интересы" : "Основные"} queueOpen={aiLanding.queue}
            onWelcome={storage === "sqlite" ? () => { setWelcomeStep("start"); setWelcomeOpen(true); } : undefined}
            analyzer={screen === "analyzer"} onOpenAnalysis={id=>void openAnalysis(id)}
            onDigest={()=>navigate("digest")} onCollect={()=>navigate("sources")} />
        )}
        <div className="statusbar">
          <span>
            <i className="dot" />{" "}
            {storage === "sqlite"
              ? t(state.data.offlineDemo ? "Синтетические материалы · без подключения к сети" : "Подключённые источники · ручной сбор")
              : t("Демонстрационный режим · источники не подключены")}
          </span>
          <span role="status">
            {storage === "sqlite"
              ? error
                ? t("Ошибка записи · изменения не подтверждены")
                : saving
                  ? t("Сохраняем изменения…")
                  : t("SQLite · изменения сохранены")
              : t("Browser demo · данные сессии")}{" "}
            · {storage === "sqlite" ? t("AI — последовательная очередь") : t("без AI-запросов")}
          </span>
        </div>
      </div>
      <ToastHost />
      {realScan && (
        <RealScanDialog
          request={realScan}
          onClose={() => setRealScan(null)}
          onResults={() => {
            setRealScan(null);
            navigate("overview");
            const newest = state.items.find((x) => x.isDemo === false);
            if (newest) choose(newest.id);
          }}
        />
      )}
      <Modal
        open={command}
        onOpenChange={setCommand}
        title={t("Поиск и команды")}
        description={t("Найдите публикацию или перейдите к разделу.")}
      >
        <div className="command-input">
          <Search size={19} />
          <input
            autoFocus
            aria-label={t("Поиск и команды")}
            value={commandQuery}
            onChange={(e) => setCommandQuery(e.target.value)}
            placeholder={t("Название материала или раздела…")}
          />
        </div>
        <div className="command-results">
          {navigation
            .filter((x) =>
              t(x.label).toLowerCase().includes(commandQuery.toLowerCase()),
            )
            .map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                onClick={() => {
                  navigate(id);
                  setCommand(false);
                }}
              >
                <Icon size={17} />
                {label}
              </button>
            ))}
          {workspaceItems
            .filter((x) =>
              `${x.title} ${x.summary}`
                .toLowerCase()
                .includes(commandQuery.toLowerCase()),
            )
            .map((x) => (
              <button
                key={x.id}
                onClick={() => {
                  navigate("overview");
                  choose(x.id);
                  setCommand(false);
                }}
              >
                <Search size={15} />
                {x.title}
              </button>
            ))}
        </div>
      </Modal>
      {storage === "sqlite" && welcomeStep !== "done" && <>
        {!welcomeOpen && <div className="welcome-resume"><Button size="sm" onClick={() => setWelcomeOpen(true)}>{t("Продолжить обучение")}</Button></div>}
        <Welcome step={welcomeStep} open={welcomeOpen} onOpen={setWelcomeOpen} onStep={setWelcomeStep}
          onVisit={(target, interests) => {
            navigate(target);
            if (interests) setSettingsEntry(current => ({ interests: true, revision: current.revision + 1 }));
          }}
          onFinish={() => { setWelcomeStep("done"); setWelcomeOpen(false); navigate("overview"); }} />
      </>}
      {collectOpen&&<CollectionDialog onClose={()=>setCollectOpen(false)} onAnalysis={()=>{setCollectOpen(false);navigate('analyzer', true);}}/>}
      <ScanDialog
        key={scanRun}
        open={scan}
        onCancel={() =>
          dispatch({
            type: "message",
            message: "Демо-проверка отменена. Находки остались в сессии.",
            kind: "info",
          })
        }
        onClose={() => {
          setScan(false);
        }}
        onComplete={() => {
          setScan(false);
          setLastScan(true);
          navigate("overview");
          dispatch({
            type: "message",
            message: "Демо-проверка завершена · 12 материалов.",
            kind: "success",
          });
        }}
      />
    </div>
  );
}
