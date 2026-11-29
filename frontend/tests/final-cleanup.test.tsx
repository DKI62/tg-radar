import {cleanup,render,screen,fireEvent,waitFor} from '@testing-library/react';
import {afterEach,describe,it,expect,vi} from 'vitest';
import {initialState,StoreProvider} from '@/app/store';
import {AIContext} from '@/features/ai/context';
import {Analysis} from '@/features/ai/Analysis';
import {DiscoveryList} from '@/features/discoveries/DiscoveryList';
import {AIProvider} from '@/features/ai/AIProvider';
import {PipelineProvider} from '@/features/ai/PipelineProvider';
import {usePipeline} from '@/features/ai/pipeline-context';
import {useStore} from '@/app/store';
import type {PipelineAdapter} from '@/bridge/pipeline';
import {BridgeError,type DataAdapter} from '@/bridge/data';
import {compactSummary,selectedForDigest,publicationStatus} from '@/features/ai/presentation';
import {makeBatch,batchMarkdown,digestSection} from '@/features/digest/export';
import type {Discovery} from '@/types/domain';
import type {SavedAnalysis,AIAdapter,AIState} from '@/bridge/ai';
afterEach(cleanup);
const item=():Discovery=>({...initialState().items[0],isDemo:false,digestSelected:false,digestDecision:null,processed:false,reviewStatus:'new',summary:'Исходная публикация. '.repeat(200)});
describe('daily reader cleanup',()=>{
  it('keeps new candidates in review section without counting them as selected',()=>{
    const items=Array.from({length:119},(_,n)=>({...item(),id:`post-${n}`}));
    expect(items.filter(selectedForDigest)).toHaveLength(0);
    expect(makeBatch(items,1).items).toHaveLength(0);
    expect(digestSection({...item(),digestSelected:true,digestDecision:'keep'})).toBe('Интересное');
  });
  it('bounds honest source fallback and hides stale or disallowed summaries',()=>{
    const saved={schema_version:4,result:{summary_ru:'AI-текст',quality:{summary_allowed:false}}} as SavedAnalysis;
    expect(compactSummary(item(),saved).isAI).toBe(false);
    expect(compactSummary(item(),saved).text.length).toBeLessThanOrEqual(601);
    saved.result.quality!.summary_allowed=true;saved.stale=true;
    expect(compactSummary(item(),saved).text).not.toContain('AI-текст');
  });
  it('shows neutral summary while omitting unsafe interpretation',()=>{
    const saved={schema_version:4,result:{summary_ru:'Нейтральная новость',why_it_matters:'Сомнительный совет',quality:{summary_allowed:true,interpretation_allowed:false}}} as SavedAnalysis;
    const summary=compactSummary(item(),saved);
    expect(summary.isAI).toBe(true);expect(summary.text).toBe('Нейтральная новость');expect(summary.why).toBe('');
  });
  it('manual exclusion wins over old automatic route in counters and export',()=>{
    const post={...item(),digestSelected:true,digestDecision:'exclude' as const};
    expect(selectedForDigest(post)).toBe(false);expect(publicationStatus(post)).toBe('В архиве');
    expect(batchMarkdown(makeBatch([post],1))).not.toContain(post.title);
  });
  it('maps queue and provider failures without inventing utility',()=>{
    expect(publicationStatus(item(),'queued')).toBe('В очереди');
    expect(publicationStatus(item(),'analyzing')).toBe('Анализируется');
    expect(publicationStatus(item(),'failed')).toContain('Исходник сохранён');
    expect(publicationStatus({...item(),aiError:'Timeout'})).toContain('Ошибка AI');
    expect(publicationStatus(item(),'waiting_for_route')).toBe('Требуется AI-маршрут');
  });
  it('counts rejected records in archive and keeps completed records out of new',()=>{
    const posts=[{...item(),id:'new'},{...item(),id:'done',processed:true},
      {...item(),id:'rejected',reviewStatus:'rejected' as const},{...item(),id:'archive',reviewStatus:'archived' as const}];
    render(<StoreProvider><DiscoveryList items={posts} selected="new" onSelect={vi.fn()} query="" setQuery={vi.fn()}/></StoreProvider>);
    const archive=screen.getByText('Архив',{exact:true}).closest('button')!;
    expect(archive).toHaveTextContent('2');fireEvent.click(archive);expect(screen.getAllByRole('listitem')).toHaveLength(2);
    fireEvent.click(screen.getByText('Новые',{exact:true}));expect(screen.getAllByRole('listitem')).toHaveLength(1);
  });
  it('diagnostics are closed by default and raw provider errors stay inside',async()=>{
    const api={result:vi.fn(async()=>({cached:null,latest:null,attempt:{status:'error',error:'RAW_PROVIDER_DETAILS'},prefilter:{score:12}}))} as unknown as AIAdapter;
    const state={settings:{mode:'ollama'},job:null} as AIState;
    render(<StoreProvider><AIContext.Provider value={{api,state,busy:false,error:null,update:vi.fn()}}><Analysis id="post" item={item()}/></AIContext.Provider></StoreProvider>);
    expect(await screen.findByRole('alert')).toHaveTextContent('Публикация сохранена');
    const details=screen.getByText('Технические детали анализа').closest('details')!;
    expect(details).not.toHaveAttribute('open');expect(details).toHaveTextContent('RAW_PROVIDER_DETAILS');
    fireEvent.click(screen.getByText('Технические детали анализа'));expect(details).toHaveAttribute('open');
  });
  it('refreshes list and idle pipeline counters after a manual analysis',async()=>{
    let analyzed=false;const post=item();const base=initialState();
    const state={settings:{mode:'ollama'},job:null} as AIState;
    const api={state:vi.fn(async()=>state),result:vi.fn(async()=>({cached:null,latest:null,attempt:null,prefilter:{score:20}})),
      start:vi.fn(async()=>{analyzed=true;return {...state,job:{id:'manual',status:'completed',completed:1,total:1}};})} as unknown as AIAdapter;
    const data={snapshot:vi.fn(async()=>({contractVersion:1 as const,...base.data,items:[post],preferences:base.preferences,revision:analyzed?1:0,
      workflowCounts:{digest:analyzed?1:0,review:0,watch:0,candidates:analyzed?0:1,active:1,archive:0}})),execute:vi.fn()};
    const pipeline={state:vi.fn(async()=>({revision:analyzed?1:0,running:false,routes:{digest:analyzed?1:0},counts:{},jobs:[]}))} as unknown as PipelineAdapter;
    function Counters(){const s=useStore();const p=usePipeline();return <p data-testid="synced-counters">{s.state.data.workflowCounts?.digest??0}/{p.state?.routes.digest??0}</p>;}
    render(<StoreProvider adapter={data}><AIProvider adapter={api}><PipelineProvider adapter={pipeline}><Analysis id={post.id} item={post}/><Counters/></PipelineProvider></AIProvider></StoreProvider>);
    fireEvent.click(await screen.findByRole('button',{name:'Анализировать материал'}));
    await waitFor(()=>expect(screen.getByTestId('synced-counters')).toHaveTextContent('1/1'));
    expect(api.start).toHaveBeenCalledTimes(1);
  });
  it.each([false,true])('rebases digest intent after queue updates, but preserves a concurrent manual decision (%s)',async(manualChanged)=>{
    const post=item();const base=initialState();
    const initial={contractVersion:1 as const,...base.data,items:[post],preferences:base.preferences};
    const fresh={...initial,revision:1,items:[{...post,notes:'Сохранённая заметка',digestDecision:manualChanged?'keep' as const:null}]};
    const execute=vi.fn().mockRejectedValueOnce(new BridgeError('REVISION_CONFLICT','stale'))
      .mockResolvedValue({...fresh,revision:2,items:[{...fresh.items[0],digestDecision:'exclude',digestSelected:false}]});
    const data={snapshot:vi.fn().mockResolvedValueOnce(initial).mockResolvedValue(fresh),execute} as DataAdapter;
    function Selection(){const s=useStore();return <><button onClick={()=>s.dispatch({type:'patch',id:post.id,patch:{digestDecision:'exclude'}})}>Exclude</button><p data-testid="choice">{s.state.items[0].digestDecision??'none'} · {s.state.items[0].notes}</p></>;}
    render(<StoreProvider adapter={data}><Selection/></StoreProvider>);
    fireEvent.click(await screen.findByText('Exclude'));
    await waitFor(()=>expect(screen.getByTestId('choice')).toHaveTextContent(`${manualChanged?'keep':'exclude'} · Сохранённая заметка`));
    expect(execute).toHaveBeenCalledTimes(manualChanged?1:2);
    if(!manualChanged){expect(execute.mock.calls[1][0].revision).toBe(1);expect(execute.mock.calls[1][0].requestId).toBe(execute.mock.calls[0][0].requestId);}
  });
});
