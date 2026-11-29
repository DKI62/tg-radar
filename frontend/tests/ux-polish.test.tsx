import {cleanup,render,screen,fireEvent,waitFor} from '@testing-library/react';
import {afterEach,it,expect,vi} from 'vitest';
import {StoreProvider,initialState} from '@/app/store';
import {PipelineContext} from '@/features/ai/pipeline-context';
import {usePipeline} from '@/features/ai/pipeline-context';
import {PipelineProvider} from '@/features/ai/PipelineProvider';
import {CollectionDialog} from '@/features/scanning/CollectionDialog';
import {QueueWorkspace} from '@/features/ai/ProcessingScreen';
import {batchMarkdown,makeBatch} from '@/features/digest/export';
import type {PipelineState} from '@/bridge/pipeline';
afterEach(cleanup);
function provider(state:Partial<PipelineState>={}){
  return {state:{running:false,jobs:[],counts:{},routes:{},total:0,run:{},offset:0,...state} as PipelineState,busy:false,error:null,command:vi.fn(async()=>true),configure:vi.fn(),refresh:vi.fn(),page:vi.fn()};
}
it('opens a fresh incremental chooser, performs no work before confirmation and sends a run-scoped window',async()=>{
  const p=provider();const close=vi.fn();
  const view=render(<PipelineContext.Provider value={p}><CollectionDialog onClose={close} onAnalysis={vi.fn()}/></PipelineContext.Provider>);
  expect(screen.getByRole('combobox',{name:'Период сбора'})).toHaveTextContent('Только новые');expect(p.command).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('combobox',{name:'Период сбора'}));fireEvent.click(screen.getByRole('option',{name:'За 30 дней'}));
  fireEvent.click(screen.getByText('Начать сбор'));await waitFor(()=>expect(p.command).toHaveBeenCalledWith('collect',undefined,undefined,30));
  view.unmount();render(<PipelineContext.Provider value={p}><CollectionDialog onClose={close} onAnalysis={vi.fn()}/></PipelineContext.Provider>);
  expect(screen.getByRole('combobox',{name:'Период сбора'})).toHaveTextContent('Только новые');
});
it('shows only ten persisted results with current routes and numerical paging without starting AI',()=>{
  const item={...initialState().items[0],isDemo:false,reviewStatus:'deferred' as const,digestSelected:false};
  const p=provider({history:{items:Array.from({length:10},(_,i)=>({id:`job-${i}`,discovery_id:item.id,title:`История ${i+1}`,publication:item,status:'completed',route:'watch'})) as NonNullable<PipelineState['history']>['items'],total:25,offset:0,pages:3}});
  render(<StoreProvider><PipelineContext.Provider value={p}><QueueWorkspace onRead={vi.fn()} onDigest={vi.fn()} onCollect={vi.fn()}/></PipelineContext.Provider></StoreProvider>);
  fireEvent.click(screen.getByRole('tab',{name:'История'}));expect(screen.getAllByText('Отложено').length).toBeGreaterThan(1);expect(screen.getByText('История 10')).toBeVisible();expect(screen.queryByText('История 11')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Страница 2'}));expect(p.page).toHaveBeenCalledWith(10);expect(p.command).not.toHaveBeenCalled();
});
it('omits empty interpretation headings while keeping the full original',()=>{
  const batch=makeBatch([{...initialState().items[0],digestSelected:true,reviewStatus:'new',processed:false}],1);
  batch.items[0].ai_interpretation={summary_ru:'Содержательная новость',why_it_matters:'',practical_use:''} as NonNullable<typeof batch.items[0]['ai_interpretation']>;
  const md=batchMarkdown(batch,'full');expect(md).toContain('Содержательная новость');expect(md).not.toContain('Почему интересно (AI):');expect(md).not.toContain('Что стоит изучить (AI):');expect(md).toContain('Начало оригинального текста');
});
it('remembers the clamped history page when later results grow the list again',async()=>{
  let count=23;const base=provider().state;
  const read=(offset=0)=>({...base,revision:0,offset,history:{items:[],total:count,offset:Math.min(offset,Math.floor((count-1)/10)*10),pages:Math.ceil(count/10)}});
  const adapter={state:vi.fn(async(offset=0)=>read(offset)),command:vi.fn(async()=>read()),configure:vi.fn(async()=>read())};
  function HistoryControls(){const p=usePipeline();return <><output data-testid="history-offset">{p.state?.history?.offset??'loading'}</output><button onClick={()=>void p.historyPage?.(20)}>Третья страница</button><button onClick={()=>void p.refresh()}>Обновить историю</button></>;}
  render(<StoreProvider><PipelineProvider adapter={adapter}><HistoryControls/></PipelineProvider></StoreProvider>);
  await waitFor(()=>expect(screen.getByTestId('history-offset')).toHaveTextContent('0'));
  fireEvent.click(screen.getByText('Третья страница'));await waitFor(()=>expect(screen.getByTestId('history-offset')).toHaveTextContent('20'));
  count=20;fireEvent.click(screen.getByText('Обновить историю'));await waitFor(()=>expect(screen.getByTestId('history-offset')).toHaveTextContent('10'));
  count=21;fireEvent.click(screen.getByText('Обновить историю'));await waitFor(()=>expect(adapter.state).toHaveBeenLastCalledWith(10));
  expect(screen.getByTestId('history-offset')).toHaveTextContent('10');expect(adapter.command).not.toHaveBeenCalled();
});
it('keeps a paused model request pending instead of claiming the queue is finished',()=>{
  const p=provider({paused:true,total:1,counts:{waiting_for_model:1}});
  render(<StoreProvider><PipelineContext.Provider value={p}><QueueWorkspace onRead={vi.fn()} onDigest={vi.fn()} onCollect={vi.fn()}/></PipelineContext.Provider></StoreProvider>);
  expect(screen.getByText('Пауза',{selector:'strong'})).toBeVisible();expect(screen.queryByText('Очередь завершена')).toBeNull();expect(p.command).not.toHaveBeenCalled();
});
