import {API_BASE,type PriceCheck} from "@/lib/api";
import {useEffect,useState} from "react";
import {place,type MerchantMap} from "@/lib/stashPricing";

export type Review={
  period?:string;priority?:number;daily?:number;hours?:number;previous?:{at:number;amount:number;currency:string};
  reference?:{price:number;low:number;high:number;source:string;n:number;observed:number}|null;
  auto_forecast?:{provisional?:boolean;at:number;amount:number;currency:string;early:boolean;price:number|null;source:string|null;n:number;chance:number|null;method:string;observations:number};
  cooldown?:boolean;
  at:number; action:"keep"|"lower"|"raise"|"remove"|"craft"|"review"|"stale";
  amount?:number;currency?:string;checkpoints:number[];changes:number;
  original?:number;market?:number;observed?:number;count?:number;cheaper?:number;source?:string;
  range?:{low:number;high:number;base:boolean;n:number};margin?:number;units?:string[];
  demand?:Record<string,{wins:number;n:number}>;
};
type Item={base:string;name:string;amount:number;currency:string;review?:Review;checks?:PriceCheck[]};

type Wallet={league:string;goal:number;lower_ex:number;panel?:{merchant?:MerchantMap}};
export default function ListingReview({items,ru,live,league}:{items:Item[];ru:boolean;live:boolean;league:string}) {
  const [wallet,setWallet]=useState<Wallet>(),[size,setSize]=useState("1x1"),[price,setPrice]=useState(""),[chance,setChance]=useState("");
  const [open,setOpen]=useState(false);
  useEffect(()=>{
    if(!live||!open)return;
    const ctl=new AbortController();
    let timer:ReturnType<typeof setTimeout>;
    async function read(){
      try{
        const res=await fetch(API_BASE+"/api/wallet",{cache:"no-store",signal:ctl.signal});
        if(!res.ok)throw Error();
        const data=await res.json();
        if(!ctl.signal.aborted)setWallet(data.league===league?data:undefined);
      }catch{if(!ctl.signal.aborted)setWallet(undefined);}
      if(!ctl.signal.aborted)timer=setTimeout(read,15000);
    }
    void read();
    return ()=>{ctl.abort();clearTimeout(timer);};
  },[league,live,open]);
  const t=(r:string,en:string)=>ru?r:en;
  const labels={
    keep:t("Оставить цену","Keep price"),lower:t("Снизить","Lower"),raise:t("Поднять","Raise"),
    remove:t("Рассмотреть снятие","Consider delisting"),craft:t("Проверить крафт · Alt+Q","Check craft · Alt+Q"),
    review:t("Проверить · Alt+E","Review · Alt+E"),stale:t("Снимок устарел или неполный","Stale or partial snapshot")
  };
  const order={craft:0,lower:1,raise:2,remove:3,keep:4,review:5,stale:6};
  const fmt=(n:number)=>n.toLocaleString(ru?"ru":"en",{maximumFractionDigits:3});
  const stamp=(n:number)=>new Date(n*1000).toLocaleString(ru?"ru":"en",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"});
  const rows=items.flatMap(item=>item.review?[{item,r:item.review}]:[]).sort((a,b)=>
    (b.r.priority??0)-(a.r.priority??0)||order[a.r.action]-order[b.r.action]||Number(!!b.r.market)-Number(!!a.r.market)||b.r.checkpoints.length-a.r.checkpoints.length);
  const forecastCount=rows.filter(({r})=>r.auto_forecast?.price!=null).length;
  const references=rows.filter(({r})=>r.reference).length;
  const broad=rows.filter(({r})=>r.reference?.source==="rarity").length;
  if(!rows.length&&!live)return null;
  const now=Date.now()/1000;
  const map=live&&wallet?.league===league?wallet.panel?.merchant:undefined;
  const [w,h]=size.split("x").map(Number);
  const daily=Number(price)*Number(chance)/100;
  const known=new Map(rows.flatMap(({r})=>r.period&&r.daily!=null&&now-r.at<=1800&&now>=r.at?[[r.period,r.daily] as const]:[]));
  const plan=daily>0&&Number.isFinite(daily)&&Number(chance)<=100&&Number(price)>0?place(map,w,h,daily,known,now):null;
  const victim=rows.find(x=>x.r.period===plan?.slot)?.item;
  const target=wallet&&wallet.goal>0?Math.max(0,wallet.goal-wallet.lower_ex):null;
  const field="rounded border border-[#684829] bg-[#140b09] px-1 py-1";
  return <details className="border-t border-[#513721] pt-1" onToggle={e=>setOpen(e.currentTarget.open)}>
    <summary className="cursor-pointer text-[#edc580]">{t("Торговые места и переоценка","Space and repricing")} · {rows.length}{rows.length?" · "+stamp(rows[0].r.at):""}</summary>
    {!!rows.length&&<p className="text-xs text-[#b8ceff]">{t("Цена в прогнозе","Forecast price")} · {forecastCount} / {rows.length} · {t("Локальные ориентиры","Local references")} · {references}{broad>0&&" · "+t("только по редкости","rarity only")+" "+broad}</p>}
    <p>{t("Близкие аналоги или Scout","Close peers or Scout")} · {rows.filter(x=>x.r.market).length} · {t("Только диапазон","Range only")} · {rows.filter(x=>x.r.range).length}</p>
    <p className="text-[#c8ac89]">{live?t("Цены меняются вручную. Диапазон группы не определяет цену вещи.","Change prices manually. Group ranges do not price an item."):t("Нужен свежий полный снимок. Рекомендации приостановлены.","Waiting for a fresh complete snapshot. Advice paused.")}</p>
    {live&&<div className="my-2 space-y-1 rounded border border-[#55371f] p-2">
      <b>{t("Стоит ли занять место?","Is it worth the space?")}</b>
      <p>{t("Введите размер, цену и шанс продажи за сутки из оценки.","Enter item size, price and 24h sale chance from appraisal.")}</p>
      <div className="flex flex-wrap gap-2">
        <select className={field} aria-label={t("Размер","Size")} value={size} onChange={e=>setSize(e.target.value)}>
          {["1x1","1x2","1x3","1x4","2x2","2x3","2x4"].map(v=><option key={v}>{v}</option>)}
        </select>
        <label><input className={field+" w-16"} type="number" min={0} step="any" value={price} onChange={e=>setPrice(e.target.value)}/> ex</label>
        <label><input className={field+" w-16"} type="number" min={0} max={100} value={chance} onChange={e=>setChance(e.target.value)}/> %</label>
      </div>
      {plan&&<>
        <p>{fmt(daily)} ex {t("за сутки","per day")} · {fmt(daily/(w*h))} ex {t("на ячейку","per cell")}</p>
        <p className="text-[#ffdb95]">{plan.action==="estimate"?t("Предварительно. Нужна карта торговца за последние 2 минуты.","Preview only. Scan merchant within 2 minutes."):
          plan.action==="free"?t("Есть свободное место","Free space"):
          plan.action==="move"?t("Можно переставить одну вещь без снятия","Move one item without delisting"):
          plan.action==="replace"&&victim?t("Вместо ","Replace ")+(victim.name||victim.base)+" · "+fmt(plan.cost!)+" ex → +"+fmt(plan.benefit!)+" ex":
          t("Выгодная замена не подтверждена.","No verified improvement.")}
          {plan.x!=null&&" · "+t("столбец ","column ")+(plan.x+1)+t(", ряд ",", row ")+(plan.y!+1)}</p>
        {target!=null&&<p>{t("До цели","Goal gap")} · {fmt(target)} ex · {t("после ожидаемой прибавки","after expected gain")} ≈ {fmt(Math.max(0,target-(plan.action==="hold"||plan.action==="estimate"?0:plan.benefit??daily)))} ex</p>}
      </>}
    </div>}
    {rows.map(({r,item},i)=>{
      const f=r.auto_forecast, ref=r.reference;
      const referenceNames:Record<string,string>={
        sold_base:t("продажи той же базы","same base sales"),sold_class:t("продажи того же класса","class sales"),
        sold_family:t("продажи группы предметов","family sales"),similar:t("похожие характеристики","similar modifiers"),
        archive:t("архив той же базы","cached base"),scout:"PoE2 Scout",class_archive:t("объявления класса","class listings"),
        rarity:t("только редкость","rarity only")
      };
      const sources:Record<string,string>={base:t("та же база","same base"),category:t("категория","category"),sales:t("продажи базы","base sales"),family:t("продажи группы","family sales"),model:t("личная модель","personal model"),appraisal:"Alt+E",archive:t("архив","archive"),scout:"Scout"};
      const action=live&&now-r.at<=1800?r.action:"stale";
      const box=map&&now>=map.seen&&now-map.seen<=120&&r.period?map.items.find(v=>v.match==="matched"&&v.offer_id===r.period):undefined;
      return <details className="border-t border-[#493022] py-1.5" key={r.period||item.base+i}>
        <summary className="cursor-pointer"><b>{item.name||item.base}</b> · {item.amount} {item.currency}
          <div className={action==="raise"||action==="craft"?"text-emerald-300":"text-[#edc580]"}>
            {labels[action]}{action!=="stale"&&r.amount?" → "+r.amount+" "+r.currency:""}
            {r.market!=null?" · ≈ "+fmt(r.market)+" ex":""}
          </div>
          {f&&<p className="text-xs text-[#b8ceff]">{t("Автопрогноз","Auto forecast")}{f.price!=null&&" · ≈ "+fmt(f.price)+" ex"}{f.chance!=null&&" · "+Math.round(f.chance*100)+"% "+t("за 24 ч","in 24h")}</p>}
          {ref&&<p className="text-xs text-amber-200">{t("Ориентир","Reference")} ≈ {fmt(ref.price)} ex · {referenceNames[ref.source]}</p>}
        </summary>
        {ref&&<div className="my-1 border-l border-amber-600 pl-2">
          <p>{stamp(ref.observed)} · {t("Наблюдений","Samples")} {ref.n}{ref.low<ref.high&&" · "+t("средние 50%","middle 50%")+" "+fmt(ref.low)+"–"+fmt(ref.high)+" ex"}</p>
          <p>{ref.source==="rarity"?t("Низкая точность. Это медиана ваших продаж той же редкости. База и свойства не учтены. Перед продажей проверьте аналоги.","Low confidence. Median of your sales at this rarity only. Check comparable items before listing."):t("Приблизительно по локальным данным. Не используется для автоматической переоценки.","Approximate local data. Excluded from automatic repricing.")}</p>
        </div>}
        {f&&<div className="my-1 border-l border-[#87602e] pl-2">
          <p>{stamp(f.at)} · {f.provisional?t("Предварительно по старому снимку","Provisional, old snapshot"):f.early?t("При обнаружении, 24 ч от выставления","First detected, 24h from listing"):t("Поздняя оценка на следующие сутки, вне проверки","Late estimate for next day, excluded from validation")}</p>
          {f.price!=null&&<p>{t("Цена","Price")} · {sources[f.source??""]??t("ориентир","estimate")}{f.n>0?" · "+f.n:""}</p>}
          {f.chance!=null&&<p>{t("Шанс при цене","Chance at")} {f.amount} {f.currency} · {f.method==="model"?sources.model:f.method==="broad"?t("мало аналогов, грубая оценка","sparse data, rough estimate"):t("по истории","history")} {f.observations||""}</p>}
        </div>}
        {r.hours!=null&&<p>{t("По текущей цене","At current price")} · {fmt(r.hours)} {t("ч","h")}</p>}
        {r.previous&&<p>{t("Ранее","Previous")} · {r.previous.amount} {r.previous.currency} · {stamp(r.previous.at)}</p>}
        {r.daily!=null&&<p>{t("Ожидаемая выручка за 24 ч","Expected 24h revenue")} · {fmt(r.daily)} ex{box&&" · "+fmt(r.daily/(box.w*box.h))+" ex "+t("на ячейку","per cell")}</p>}
        {r.observed!=null&&<p>{t("Возраст данных","Data age")} · {Math.max(0,Math.floor((now-r.observed)/60))} {t("мин","min")}</p>}
        {action==="raise"&&<p>{t("Цена заметно ниже близких аналогов.","Asking well below comparable listings.")}</p>}
        {action==="lower"&&<p>{t("За сутки не продано, аналоги дешевле.","Unsold for a day with cheaper peers.")}</p>}
        {action==="remove"&&<p>{t("Неделя без продажи у нижней границы цен. Проверьте спрос перед снятием.","A week at the price floor. Check demand before removing.")}</p>}
        {action==="keep"&&!r.cooldown&&<p>{t("Нет устойчивого разрыва с рынком или прошло меньше суток.","Near peers or under one day.")}</p>}
        {live&&r.cooldown&&<p>{t("Цена уже менялась. Ждём сутки и новые аналоги.","Price changed. Wait one day and collect new peers.")}</p>}
        {r.original!=null&&<p>{t("До выставления","Before listing")} · {fmt(r.original)} ex</p>}
        {r.observed&&<p>{r.source==="scout"?"Scout":t("Архив","Archive")} · {stamp(r.observed)} {r.count!=null&&t(" · аналогов "," · peers ")+r.count} {r.cheaper!=null&&t(" · дешевле "," · cheaper ")+r.cheaper}</p>}
        {r.range&&<p>{r.range.base?t("Та же база","Same base"):t("Та же категория","Same class")} · {fmt(r.range.low)}–{fmt(r.range.high)} ex · {r.range.n} {t("объявл. за сутки, средние 50%","asks in 24h, middle 50%")}</p>}
        {!r.market&&!r.range&&<p>{t("Мало сопоставимых цен","Not enough comparable prices")}</p>}
        {action==="craft"&&<p>{r.units?.join(" → ")} · ≈ +{r.margin&&fmt(r.margin)} ex</p>}
        <p>{t("Изменений цены","Price changes")} · {r.changes} · {r.checkpoints.length?r.checkpoints.join(" / ")+t(" ч без продажи"," h unsold"):t("До суток или мало данных","Under 24h or unknown")}</p>
        <p>{t("Продано похожих при близкой цене","Similar items sold around this price")} · {["24","48","72"].map(h=>h+t(" ч "," h ")+(r.demand?.[h]?r.demand[h].wins+"/"+r.demand[h].n:"—")).join(" · ")}</p>
        {item.checks?.map(c=><p key={c.at}>{stamp(c.at)} · ≈ {fmt(c.market)} ex</p>)}
      </details>;
    })}
  </details>;
}
