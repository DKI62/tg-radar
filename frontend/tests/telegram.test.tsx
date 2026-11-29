import {cleanup,render,screen} from '@testing-library/react';
import {afterEach,describe,it,expect} from 'vitest';
import {StoreProvider,initialState} from '@/app/store';
import {TelegramPost} from '@/features/reader/TelegramPost';
import {batchMarkdown,makeBatch,dailyItems} from '@/features/digest/export';
import type {Discovery} from '@/types/domain';
afterEach(cleanup);
function post(text:string,extra:Partial<Discovery['telegram']>={}):Discovery {
  return {...initialState().items[0],isDemo:false,digestSelected:false,sourceType:'Telegram',sourceName:'Fixture channel',summary:text.slice(0,700),telegram:{channelId:123,channelName:'Fixture channel',username:'fixture',messageId:1,messageIds:[1],groupedId:null,linkOnly:false,aiAllowed:false,messages:[{id:1,text,date:new Date().toISOString(),editedAt:null,mediaType:null,forward:null}],...extra}};
}
describe('Telegram content-first reader and daily digest',()=>{
  it('renders the complete long text literally, preserving newlines and the final paragraph',()=>{
    const text='Первый абзац\n\n'+('Технический текст <literal>\n'.repeat(1400))+'ПОСЛЕДНИЙ АБЗАЦ';
    const {container}=render(<StoreProvider><TelegramPost item={post(text)}/></StoreProvider>);
    expect(container.querySelector('.telegram-text')?.textContent).toBe(text);
    expect(container.querySelector('literal')).toBeNull();
  });
  it('shows both captions in one album and explains unavailable external article content',()=>{
    const item=post('Подпись 1',{groupedId:'77',messageIds:[1,2],messages:[{id:1,text:'Подпись 1',date:'',editedAt:null,mediaType:'MessageMediaPhoto',forward:null},{id:2,text:'Подпись 2',date:'',editedAt:null,mediaType:'MessageMediaPhoto',forward:null}]});
    const {rerender}=render(<StoreProvider><TelegramPost item={item}/></StoreProvider>);
    expect(screen.getByText('Подпись 1')).toBeVisible();expect(screen.getByText('Подпись 2')).toBeVisible();expect(screen.getByText('Альбом · 2 сообщений')).toBeVisible();
    rerender(<StoreProvider><TelegramPost item={post('https://example.org/article',{linkOnly:true})}/></StoreProvider>);
    expect(screen.getByText(/Текст внешней статьи не получен/)).toBeVisible();
  });
  it('keeps a new source-only post available without AI and respects exclusion and completed history',()=>{
    const item=post('Полезная исходная публикация');
    expect(dailyItems([item])).toHaveLength(0);
    expect(dailyItems([{...item,digestSelected:true,digestDecision:'keep'}])).toHaveLength(1);
    expect(dailyItems([{...item,digestDecision:'exclude'}])).toHaveLength(0);
    expect(dailyItems([{...item,processed:true}])).toHaveLength(0);
    const markdown=batchMarkdown(makeBatch([{...item,digestSelected:true,digestDecision:'keep',reviewStatus:'new'}],1,'2026-11-03T00:00:00Z'));
    expect(markdown).not.toContain('## Требует просмотра');expect(markdown).toContain('Полезная исходная публикация');
    expect(markdown).not.toContain('AI_TIMEOUT');
  });
  it('exports only a short source excerpt and never the full Telegram body',()=>{
    const item={...post('Источник '.repeat(2000)+'КОНЕЦ ПОЛНОГО ТЕКСТА'),digestSelected:true,reviewStatus:'new' as const};
    const markdown=batchMarkdown(makeBatch([item],1));
    expect(markdown).not.toContain('КОНЕЦ ПОЛНОГО ТЕКСТА');expect(markdown.length).toBeLessThan(2500);
  });
});
