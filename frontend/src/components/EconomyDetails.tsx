import {useState} from "react";

type Sale={at:number;name?:string;base?:string;amount:number;currency:string};
type Entry=Sale & {reason:string;outcome:string;observed?:number;quote?:number;unit?:string;source?:string;error?:number;chance?:string};
type Craft=Sale & {cost_at:number;material:string;cost:number;baseline:number|null;net:number|null;profit:number|null;revenue:number|null};
export type Details={audit?:Entry[];realized?:{rows:Craft[];unmatched:number;complete:number;profit:number|null}};
const box="rounded-lg border border-[#51331e] bg-[#1a100d] p-3 space-y-2";
const title="cursor-pointer font-semibold text-[#edc580]";
const line="border-t border-[#493021] pt-2";
export default function EconomyDetails({data,ru}:{data:Details;ru:boolean}){
  const [mode,set]=useState("all");
  const [limit,more]=useState(15);
  const t=(r:string,en:string)=>ru?r:en;
  const money=(n:number|null)=>n==null?"—":n.toLocaleString(ru?"ru":"en",{maximumFractionDigits:3})+" ex";
  const stamp=(n:number)=>new Date(n*1000).toLocaleString(ru?"ru":"en",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"});
  const names:Record<string,string>={sold:"До 24 ч",late:"Позже суток",unknown:"Срок неизвестен",interval:"Срок неточен",gap:"Пропуск наблюдений",
    repriced:"Цена менялась",no_profile:"Нет характеристик",no_start:"Нет даты выставления",no_forecast:"Нет оценки до объявления",
    ambiguous:"Несколько совпадений",no_rate:"Нет курса",linked:"Сопоставлено",high:"Высокий",medium:"Средний",low:"Низкий",
    receipts:"Мои продажи",prediction:"Модель",saved:"Архив",market:"Рынок",reference:"Ориентир",legacy:"Старая оценка"};
  const label=(k:string)=>ru?names[k]||k:k;
  const rows=(data.audit||[]).filter(r=>mode==="all"||(mode==="unknown"?r.error==null:mode==="over"?(r.error??0)>0:
    mode==="under"?(r.error??0)<0:r.outcome===mode));
  const result=data.realized;
  return <>
    <details className={box}>
      <summary className={title}>{t("Журнал качества оценок","Appraisal journal")} · {rows.length}</summary>
      <select aria-label={t("Результат","Outcome")} value={mode} onChange={e=>{set(e.target.value);more(15);}} className="max-w-full rounded border border-[#674829] bg-black p-1">
        {["all","over","under","sold","late","repriced","unknown"].map((k,i)=><option value={k} key={k}>
          {(ru?["Все продажи","Завышено","Занижено","До суток","Позже суток","Цена менялась","Без сравнения"]:["All sales","Overpriced","Underpriced","Within a day","Later","Repriced","No comparison"])[i]}</option>)}
      </select>
      <p>{t("Знак + означает, что прогноз был выше цены сделки. Для разных валют нужен курс на момент оценки.","Positive error means the forecast was higher. Cross-currency errors use the frozen rate.")}</p>
      {rows.slice(0,limit).map((r,i)=><div className={line} key={i}>
        <b>{r.name||r.base} · {stamp(r.at)}</b>
        <p>{r.quote!=null?r.quote+" "+r.unit:"—"} → {r.amount} {r.currency} · {r.error!=null?(r.error>0?"+":"")+r.error+"%":label(r.reason)}</p>
        <p className="text-[#c7a781]">{r.observed&&stamp(r.observed)+" · "}{r.source&&label(r.source)+" · "}{r.chance&&label(r.chance)+" → "}{label(r.outcome)}</p>
      </div>)}
      {rows.length>limit&&<button className={title} onClick={()=>more(limit+25)}>{t("Ещё","More")}</button>}
    </details>
    {result&&<details className={box}>
      <summary className={title}>{t("Продажи после крафта","Craft sales")} · {result.complete}/{result.rows.length} · {money(result.profit)}</summary>
      <p>{t("По дате продажи. Из выручки вычитаем записанный шаг и оценку вещи до него. Это вклад шага, не вся цепочка. Курсы на дату сделки.","By sale date. Step contribution subtracts recorded cost and prior item value at historical rates, not the entire chain.")}</p>
      <p>{t("Расходы периода без однозначной продажи","Period expenses without a clear sale")} · {money(result.unmatched)}</p>
      {!result.rows.length&&<p>{t("После применения сферы снова нажмите Alt+Q и подтвердите расход. Дождитесь продажи у торговца.","Use Alt+Q again after crafting, confirm the expense and wait for a merchant sale.")}</p>}
      {result.rows.map((r,i)=><div className={line} key={i}><b>{r.name||r.base} · {stamp(r.at)}</b>
        <p>{r.amount} {r.currency} ≈ {money(r.revenue)} · {stamp(r.cost_at)} · {r.material} − {money(r.cost)}</p>
        <p>{t("После материалов","After materials")} {money(r.net)} · {t("До крафта","Before craft")} {money(r.baseline)}</p>
        <strong className={r.profit==null?"text-amber-300":r.profit<0?"text-rose-300":"text-emerald-300"}>{r.profit==null?t("Недостаточно данных","Insufficient data"):t("Результат","Result")+" "+money(r.profit)}</strong>
      </div>)}
    </details>}
  </>;
}
