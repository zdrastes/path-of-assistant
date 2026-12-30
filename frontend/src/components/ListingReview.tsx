import type {PriceCheck} from "@/lib/api";

export type Review={
  cooldown?:boolean;
  at:number; action:"keep"|"lower"|"raise"|"remove"|"craft"|"review"|"stale";
  amount?:number;currency?:string;checkpoints:number[];changes:number;
  original?:number;market?:number;observed?:number;count?:number;cheaper?:number;source?:string;
  range?:{low:number;high:number;base:boolean;n:number};margin?:number;units?:string[];
  demand?:Record<string,{wins:number;n:number}>;
};
type Item={base:string;name:string;amount:number;currency:string;review?:Review;checks?:PriceCheck[]};

export default function ListingReview({items,ru,live}:{items:Item[];ru:boolean;live:boolean}) {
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
    order[a.r.action]-order[b.r.action]||Number(!!b.r.market)-Number(!!a.r.market)||b.r.checkpoints.length-a.r.checkpoints.length);
  if(!rows.length)return null;
  return <details className="border-t border-[#513721] pt-1">
    <summary className="cursor-pointer text-[#edc580]">{t("Переоценка","Reprice")} · {rows.length} · {stamp(rows[0].r.at)}</summary>
    <p>{t("Близкие аналоги или Scout","Close peers or Scout")} · {rows.filter(x=>x.r.market).length} · {t("Только диапазон","Range only")} · {rows.filter(x=>x.r.range).length}</p>
    <p className="text-[#c8ac89]">{live?t("Цены меняются вручную. Диапазон группы не определяет цену вещи.","Change prices manually. Group ranges do not price an item."):t("Нужен свежий полный снимок. Рекомендации приостановлены.","Waiting for a fresh complete snapshot. Advice paused.")}</p>
    {rows.map(({r,item},i)=>{
      const action=live?r.action:"stale";
      return <details className="border-t border-[#493022] py-1.5" key={item.base+i}>
        <summary className="cursor-pointer"><b>{item.name||item.base}</b> · {item.amount} {item.currency}
          <div className={action==="raise"||action==="craft"?"text-emerald-300":"text-[#edc580]"}>
            {labels[action]}{live&&r.amount?" → "+r.amount+" "+r.currency:""}
            {r.market!=null?" · ≈ "+fmt(r.market)+" ex":""}
          </div>
        </summary>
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
