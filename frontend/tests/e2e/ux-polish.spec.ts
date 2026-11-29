import {test,expect,type Page} from '@playwright/test';
test.setTimeout(120000);
const methods=['get_app_info','get_runtime_status','get_data_snapshot','get_discoveries_page','get_discovery','apply_data_action','get_pipeline_state','pipeline_command','configure_pipeline','manage_publications','get_ai_state','configure_ai','get_ai_result','get_telegram_state'];
async function call(method:string,args:unknown[]=[]){return(await fetch('http://127.0.0.1:8766/',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({method,args})})).json();}
async function native(page:Page){await page.addInitScript(names=>{Object.defineProperty(navigator,'userAgent',{value:navigator.userAgent+' TG-Radar-Native/1.0'});window.pywebview={api:Object.fromEntries(names.map(method=>[method,async(...args:unknown[])=>{return(await fetch('http://127.0.0.1:8766/',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({method,args})})).json();}]))} as never;},methods);await page.goto('/');}
test('AI navigation is passive; ten-row history follows current routes and deletion; Review stays readable',async({page})=>{
  await call('polish_profile',[true]);await call('polish_history');
  try{
    await native(page);const before=(await call('ai_fixture',['success'])).calls;
    await page.getByRole('navigation',{name:'Главная навигация'}).getByRole('button',{name:'Источники',exact:true}).click();
    await page.getByRole('button',{name:'Собрать новости',exact:true}).click();
    await expect(page.getByRole('combobox',{name:'Период сбора'})).toContainText('Только новые');
    await page.getByRole('combobox',{name:'Период сбора'}).click();await page.getByRole('option',{name:'За 30 дней',exact:true}).click();
    expect((await call('get_pipeline_state',[0])).data.running).toBe(false);await page.getByRole('button',{name:'Отмена',exact:true}).click();
    await page.getByRole('navigation',{name:'Главная навигация'}).getByRole('button',{name:'Источники',exact:true}).click();
    await page.getByRole('button',{name:'Собрать новости',exact:true}).click();await expect(page.getByRole('combobox',{name:'Период сбора'})).toContainText('Только новые');await page.getByRole('button',{name:'Отмена',exact:true}).click();
    await page.locator('.ai-navigation').click();await page.getByRole('tab',{name:'История',exact:true}).click();
    await expect(page.getByRole('heading',{name:'AI Control Center'})).toBeVisible();expect((await call('ai_fixture',['success'])).calls).toBe(before);
    await expect(page.locator('.processing-history>.history-pagination')).toBeVisible();await expect(page.locator('.processing-history .history-open')).toHaveCount(10);
    await expect(page.locator('.history-copy').first()).toContainText('release 1');await page.getByRole('button',{name:'Страница 3',exact:true}).click();await expect(page.locator('.processing-history .history-open')).toHaveCount(3);
    await expect(page.locator('.history-copy').first()).toContainText('release 21');
    const snapshot=(await call('get_data_snapshot')).data;
    await call('apply_data_action',[{contractVersion:1,requestId:crypto.randomUUID(),revision:snapshot.revision,action:{type:'patch',id:'polish-history-20',patch:{digestDecision:'later'}}}]);
    await page.getByRole('button',{name:'Страница 3',exact:true}).click();await expect(page.locator('.processing-history .history-open').first()).toContainText('Отложено');
    const current=(await call('get_data_snapshot')).data;
    await call('apply_data_action',[{contractVersion:1,requestId:crypto.randomUUID(),revision:current.revision,action:{type:'patch',id:'polish-history-20',patch:{digestDecision:'review'}}}]);
    await page.getByRole('button',{name:'Страница 3',exact:true}).click();
    await page.getByRole('navigation',{name:'Главная навигация'}).getByRole('button',{name:'На проверку',exact:true}).click();
    for(const n of [21,22,23]){
      const card=page.getByRole('listitem').filter({has:page.getByRole('heading',{name:`История: Python MCP release ${n}`,exact:true})});
      await card.getByRole('button',{name:'Удалить',exact:true}).click();await page.getByRole('dialog').getByRole('button',{name:'Подтверждаю',exact:true}).click();await expect(page.getByRole('dialog')).toBeHidden();
    }
    await page.locator('.ai-navigation').click();await page.getByRole('tab',{name:'История',exact:true}).click();await expect(page.getByRole('button',{name:'Страница 2',exact:true})).toHaveAttribute('aria-current','page');await expect(page.getByRole('button',{name:'Страница 3',exact:true})).toHaveCount(0);await expect(page.locator('.processing-history .history-open')).toHaveCount(10);
    await call('polish_history',['append']);await page.getByRole('navigation',{name:'Главная навигация'}).getByRole('button',{name:'Обзор',exact:true}).click();await page.locator('.ai-navigation').click();
    await expect(page.getByRole('tab',{name:'Сейчас',exact:true})).toHaveAttribute('aria-selected','true');
    await page.getByText('Управление заданиями',{exact:true}).click();
    await expect(page.getByRole('region',{name:'Задания очереди'}).getByRole('button',{name:'История: Python MCP release 1',exact:true})).toBeVisible();
    await page.getByRole('tab',{name:'История',exact:true}).click();
    await expect(page.getByRole('button',{name:'Страница 2',exact:true})).toHaveAttribute('aria-current','page');await expect(page.getByRole('button',{name:'Страница 3',exact:true})).toBeVisible();
    await page.getByRole('button',{name:'Страница 3',exact:true}).click();await expect(page.locator('.processing-history .history-open')).toHaveCount(1);await expect(page.locator('.history-copy')).toContainText('release 24');
    await page.getByRole('button',{name:'Скрыть из истории: История: Python MCP release 24',exact:true}).click();
    await expect(page.getByRole('button',{name:'Страница 2',exact:true})).toHaveAttribute('aria-current','page');
    expect((await call('get_pipeline_state',[0])).data.history.total).toBe(20);
    expect((await call('get_data_snapshot')).data.items.some((item:{id:string})=>item.id==='polish-history-23')).toBe(true);
    await page.reload();await page.locator('.ai-navigation').click();await page.getByRole('tab',{name:'История',exact:true}).click();
    await expect(page.getByRole('heading',{name:/История обработки 20/})).toBeVisible();
    await page.setViewportSize({width:1100,height:760});await page.getByRole('navigation',{name:'Главная навигация'}).getByRole('button',{name:'На проверку',exact:true}).click();
    const title=page.locator('.discovery-copy h3').first();await expect(title).toBeVisible();expect((await title.boundingBox())!.width).toBeGreaterThan(140);
    const action=page.locator('.review-item-actions').first();await expect(action).toBeVisible();expect((await action.boundingBox())!.width).toBeGreaterThan(200);
    await expect(action.getByRole('button',{name:'Удалить',exact:true})).toBeVisible();await expect(action.getByRole('button',{name:'Восстановить выбранные',exact:true})).toHaveCount(0);
    await page.screenshot({path:'../.tools/ux-polish-review-1100.png'});
  }finally{await call('polish_profile',[false]);}
});
