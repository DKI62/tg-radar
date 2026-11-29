import {act,cleanup,render,screen,fireEvent,waitFor} from '@testing-library/react';
import {afterEach,it,expect,vi} from 'vitest';
import {initialState,StoreProvider} from '@/app/store';
import {makeBatch,batchMarkdown,splitExport,contextMarkdown,digestTitle} from '@/features/digest/export';
import {QueueWorkspace} from '@/features/ai/ProcessingScreen';
import {PipelineContext} from '@/features/ai/pipeline-context';
import {PublicationActions} from '@/features/settings/PublicationActions';
import {SplitControl} from '@/features/settings/Settings';
import {App} from '@/app/App';
import {managePublications} from '@/bridge/publications';
import type {PipelineState} from '@/bridge/pipeline';
import type {Discovery} from '@/types/domain';
vi.mock('@/bridge/publications',()=>({managePublications:vi.fn()}));
afterEach(()=>{cleanup();vi.clearAllMocks();});
async function clickReady(name: string) {
  const button = await screen.findByRole('button', {name});
  await waitFor(() => expect(button).toBeEnabled());
  await act(async () => {
    fireEvent.click(button);
  });
}
const post=()=>({...initialState().items[0],isDemo:false,reviewStatus:'new' as const,digestSelected:true,processed:false,summary:'Краткий источник',content:{normalized:'Полный оригинал '.repeat(10000)+'КОНЕЦ ОРИГИНАЛА'} as NonNullable<Discovery['content']>});
it('opens the dashboard and shows a compact empty Review when no decisions remain',async()=>{
  const base=initialState();const snapshot={contractVersion:1 as const,...base.data,workflowCounts:{active:1,review:0,digest:1,watch:0,candidates:0,archive:0},items:[post()],preferences:base.preferences};
  render(<StoreProvider adapter={{snapshot:async()=>snapshot,execute:vi.fn()}}><App/></StoreProvider>);
  expect(await screen.findByRole('heading',{name:'Обзор'})).toBeVisible();
  fireEvent.click(screen.getByRole('navigation',{name:'Главная навигация'}).querySelector('[aria-label="На проверку"]')!);
  expect(screen.getByText('Всё разобрано')).toBeVisible();expect(screen.queryByText('Скопировать всё для ChatGPT')).not.toBeInTheDocument();
});
it('chooses digest titles at local boundaries and exports the saved title',()=>{
  for(const [hour,title] of [[0,'Ночной обзор'],[5,'Ночной обзор'],[6,'Утренний обзор'],[11,'Утренний обзор'],[12,'Дневной обзор'],[17,'Дневной обзор'],[18,'Вечерний обзор'],[23,'Вечерний обзор']] as const)
    expect(digestTitle(new Date(2026,10,6,hour))).toBe(title);
  expect(batchMarkdown(makeBatch([post()],1,new Date(2026,10,6,22).toISOString(),'Утренний обзор'))).toContain('# TG Radar — Утренний обзор');
});
it('updates the slider locally during dragging and commits only the final value',()=>{
  const commit=vi.fn();render(<SplitControl value={50} onCommit={commit}/>);
  const slider=screen.getByRole('slider',{name:'Пропорции панелей'});
  for(const value of [51,52,54,58,62]) fireEvent.change(slider,{target:{value}});
  expect(screen.getByText('Доля списка: 62%')).toBeVisible();expect(commit).not.toHaveBeenCalled();
  fireEvent.pointerUp(slider);fireEvent.blur(slider);expect(commit).toHaveBeenCalledTimes(1);expect(commit).toHaveBeenCalledWith(62);
});
it('prepares Review content without claiming clipboard success and reports a denied copy',async()=>{
  const base=initialState();const snapshot={contractVersion:1 as const,...base.data,items:[post()],preferences:base.preferences};
  vi.mocked(managePublications).mockResolvedValueOnce({count:1,protected:0,analyses:0,jobs:0,notes:0,token:'review',items:[post()]});
  const writeText=vi.fn().mockRejectedValue(new Error('denied'));Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText}});
  render(<StoreProvider adapter={{snapshot:async()=>snapshot,execute:vi.fn()}}><PublicationActions scope="review"/></StoreProvider>);
  await clickReady('Скопировать всё для ChatGPT');
  expect(await screen.findByLabelText('Полный контекст Review')).toBeVisible();expect(writeText).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText('Скопировать часть'));expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось скопировать');
});
it('prepares a paginated long Review export without dropping content',async()=>{
  const base=initialState();const a=post();const b={...post(),id:'second',title:'Вторая публикация'};
  const snapshot={contractVersion:1 as const,...base.data,items:[a,b],preferences:base.preferences};
  const summary={count:2,protected:0,analyses:0,jobs:0,notes:0,token:'same-set'};
  vi.mocked(managePublications).mockResolvedValueOnce({...summary,items:[a],nextOffset:1}).mockResolvedValueOnce({...summary,items:[b],nextOffset:null});
  render(<StoreProvider adapter={{snapshot:async()=>snapshot,execute:vi.fn()}}><PublicationActions scope="review"/></StoreProvider>);
  await clickReady('Скопировать всё для ChatGPT');
  await screen.findByLabelText('Полный контекст Review');
  expect(managePublications).toHaveBeenLastCalledWith(expect.objectContaining({offset:1,limit:25,token:'same-set'}));
  const parts:string[]=[];for(;;){parts.push((screen.getByLabelText('Полный контекст Review') as HTMLTextAreaElement).value);const next=screen.getByRole('button',{name:'Следующая часть'});if(next.hasAttribute('disabled'))break;fireEvent.click(next);}
  expect(parts.join('')).toBe(contextMarkdown([a,b],'На проверку'));
});
it('shows clipboard success inside the open Review dialog only after the write completes',async()=>{
  const base=initialState();const snapshot={contractVersion:1 as const,...base.data,items:[post()],preferences:base.preferences};
  vi.mocked(managePublications).mockResolvedValueOnce({count:1,protected:0,analyses:0,jobs:0,notes:0,token:'review',items:[post()]});
  const writeText=vi.fn().mockResolvedValue(undefined);Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText}});
  render(<StoreProvider adapter={{snapshot:async()=>snapshot,execute:vi.fn()}}><PublicationActions scope="review"/></StoreProvider>);
  await clickReady('Скопировать всё для ChatGPT');
  await screen.findByLabelText('Полный контекст Review');fireEvent.click(screen.getByText('Скопировать часть'));
  expect(await screen.findByRole('status')).toHaveTextContent('Часть 1 скопирована.');expect(writeText).toHaveBeenCalledOnce();
});
it('exports selected only, includes complete originals in full mode and splits without data loss',()=>{
  const selected=post();const hidden={...post(),id:'pending',digestSelected:false,title:'НЕ В ДАЙДЖЕСТЕ'};
  const batch=makeBatch([selected,hidden],1);expect(batch.items).toHaveLength(1);
  const brief=batchMarkdown(batch);expect(brief).not.toContain('КОНЕЦ ОРИГИНАЛА');expect(brief).not.toContain(hidden.title);
  const full=batchMarkdown(batch,'full');expect(full).toContain(selected.content.normalized);expect(full).not.toContain(hidden.title);
  const parts=splitExport(full);expect(parts.length).toBeGreaterThan(1);expect(parts.join('')).toBe(full);
  expect(contextMarkdown([hidden],'На проверку')).toContain(hidden.content.normalized);
});
it('shows real phases and results while presentation never starts or delays inference',()=>{
  const command=vi.fn(async()=>true);const current={id:'j',discovery_id:post().id,title:'Технический релиз',status:'analyzing',model:'qwen3.5:2b-q4_K_M',started_at:new Date().toISOString()};
  const state={running:true,current:{...current,actual_model:'fixture/previous-cloud'},aiRoute:{provider:'ollama',model:current.model},counts:{queued:2},routes:{digest:0,watch:0,review:0,archive:0},total:3,jobs:[current],run:{}} as unknown as PipelineState;
  const provider={state,busy:false,error:null,command,configure:vi.fn(),refresh:vi.fn(),page:vi.fn()};
  const f=render(<StoreProvider><PipelineContext.Provider value={provider}><QueueWorkspace onRead={vi.fn()} onDigest={vi.fn()} onCollect={vi.fn()}/></PipelineContext.Provider></StoreProvider>);
  expect(screen.getByRole('tab',{name:'Сейчас'})).toHaveAttribute('aria-selected','true');expect(screen.getByRole('region',{name:'Текущая публикация'})).toHaveAttribute('aria-busy','true');
  expect(screen.getByRole('region',{name:'Текущая публикация'})).toHaveTextContent('Маршрут qwen3.5:2b-q4_K_M');
  expect(screen.queryByText(/fixture\/previous-cloud/)).not.toBeInTheDocument();
  expect(command).not.toHaveBeenCalled();fireEvent.click(screen.getByText('Остановить после текущей задачи'));expect(command).toHaveBeenCalledWith('finish_current');
  const finished={...current,status:'completed',completed_at:new Date().toISOString(),route:'digest',reason:'Полезный инструмент'};
  f.rerender(<StoreProvider><PipelineContext.Provider value={{...provider,state:{...state,current:null,jobs:[finished],recentResults:[finished],counts:{completed:1,queued:2}} as unknown as PipelineState}}><QueueWorkspace onRead={vi.fn()} onDigest={vi.fn()} onCollect={vi.fn()}/></PipelineContext.Provider></StoreProvider>);
  expect(screen.getByRole('article',{name:'Последнее решение'})).toHaveTextContent('Полезный инструмент');
  fireEvent.click(screen.getByRole('tab',{name:'История'}));expect(screen.getByText(/Полезный инструмент/)).toBeVisible();expect(command).toHaveBeenCalledTimes(1);
});
it('requires a count preview and explicit confirmation before destructive reset',async()=>{
  const base=initialState();const snapshot={contractVersion:1 as const,...base.data,items:[post()],preferences:base.preferences};
  vi.mocked(managePublications).mockResolvedValueOnce({count:119,protected:25,analyses:4,jobs:100,notes:3,token:'confirmed-list'}).mockResolvedValueOnce({count:119,protected:25,analyses:4,jobs:100,notes:3,token:'confirmed-list',backup:'backup.sqlite3'});
  render(<StoreProvider adapter={{snapshot:async()=>snapshot,execute:vi.fn()}}><PublicationActions scope="all"/></StoreProvider>);
  await clickReady('Очистить публикации и начать заново');
  expect(await screen.findByRole('dialog')).toHaveTextContent('Публикаций: 119');expect(managePublications).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByText('Подтверждаю'));await waitFor(()=>expect(managePublications).toHaveBeenCalledTimes(2));
  expect(managePublications).toHaveBeenLastCalledWith(expect.objectContaining({operation:'reset',token:'confirmed-list',confirm:true,days:3}));
});
