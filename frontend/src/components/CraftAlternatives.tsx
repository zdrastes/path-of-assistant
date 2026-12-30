import type { CraftResult } from "@/lib/api";
import { chooseRoute, fitsBudget, type RouteOption } from "@/lib/craftAlternatives";
import { material } from "./CraftCalculator";
import {firstOperation} from "@/lib/compactCard";

export default function CraftAlternatives({result,ru,left,free}:{result:CraftResult;ru:boolean;left:number|null;free:number|null}){
  const data=result.alternatives;
  if(!data?.rows.length)return null;
  const t=(r:string,e:string)=>ru?r:e;
  const n=(v:number)=>v.toLocaleString(ru?"ru":"en",{maximumSignificantDigits:4});
  const signed=(v:number)=>(v>0?"+":"")+n(v)+" ex";
  const label=(r:RouteOption)=>r.kind==="rune"?r.target:r.units.map(u=>material(u,ru)).join(" → ");
  const pick=chooseRoute(data,left,free);
  const known=left!=null&&free!=null;
  const fits=(r:RouteOption)=>fitsBudget(r,data.base,left,free);
  const above=known?data.rows.filter(r=>!fits(r)):[];
  const visible=known?data.rows.filter(fits):data.rows;
  const row=(r:RouteOption)=><details key={r.units.join("+")} className="border-t border-[#553821] py-1">
    <summary className="cursor-pointer break-words">{label(r)} · <b>{signed(r.ev)}</b>
      {r.conditional&&t(" · условно"," · provisional")}</summary>
    {r.kind!=="rune"&&r.target&&<p>{r.target}</p>}
    <p>{t("Материалы в среднем","Mean materials")} {n(r.cost)} ex · {t("Под риском","At risk")} {n(r.exposure)} ex</p>
    {r.kind==="tree"&&<p>{t("Показана одна ветка. После каждого шага снова нажмите Alt+Q.","One example branch. Press Alt+Q again after each step.")}</p>}
    {r.kind!=="rune"&&<p>{t("Доля исходов с ценой","Priced outcomes")} · {n(r.coverage*100)}%</p>}
    {!!r.misses&&<p>{t("Для промахов учтены продажи","Misses priced from sales")} · {r.misses}</p>}
    {r.required!=null&&r.half!=null&&r.retained!=null&&<>
      <p>{t("Промах без выручки / за ½ цены / по текущей цене","Miss without proceeds / half / full current value")}</p>
      <p>{signed(r.zero)} / {signed(r.half)} / {signed(r.retained)}</p>
      <p>{t("Безубыточность при продаже промаха от","Break-even miss price")} {n(Math.max(0,r.required))} ex</p>
    </>}
  </details>;
  const cached=result.saved_age!=null||result.archive_age!=null||result.saved_rates;
  const reason=!known?t("Проверьте баланс и историю вещи.","Check balance and item history.")
    : data.truncated?t("Поиск не завершён.","Search incomplete.")
    : data.rows.some(r=>r.ev>0&&r.conditional)?t("Не хватает точных весов или цен.","Missing verified weights or prices.")
    : above.some(r=>r.ev>0)?t("Прибыльные варианты превышают лимит.","Profitable routes exceed the limit.")
    : t("Расходы и риск промаха перекрывают выгоду.","Costs and failed rolls outweigh gains.");
  const unsure=!known||data.truncated||data.rows.some(r=>r.ev>0&&r.conditional);
  return <section className="space-y-1 rounded border border-[#6c4827] bg-[#190f09] p-2 text-xs">
    <strong className={"block break-words text-sm "+(pick&&!cached?"text-emerald-300":"text-amber-200")}>{pick?
      (cached?t("Сначала обновите цены","Refresh quotes first"):t("Следующий шаг","Next step"))+" · "+
      (pick.kind==="rune"?pick.target:firstOperation(pick).map(u=>material(u,ru)).join(" → ")):
      unsure||result.action==="hold"||result.action==="vendor"?t("Остановиться и проверить данные","Stop and verify"):
      t("Продать без дальнейших затрат","Sell without spending more")}</strong>
    <p className="text-[#ffdb95]">{t("Как есть","As is")} ≈ {n(data.base)} ex
      {pick&&<> · {t("Выгода в среднем","Expected gain")} {signed(pick.ev)}</>}
    </p>
    {pick?<><p>{pick.firstCost==null?t("Материалы в среднем","Mean materials"):t("Расход на шаг","Step cost")} ≈ {n(pick.firstCost??pick.cost)} ex · {t("Под риском","At risk")} {n(pick.exposure)} ex</p>
      <p className="text-[11px]">{cached?t("Цены из архива. Не тратьте валюту до проверки.","Saved quotes. Verify before spending."):
        t("Один шаг → Alt+Q. Остановитесь, если выгода ≤ 0 или риск выше лимита.","One step → Alt+Q. Stop at no gain or over budget.")}</p>
    </>:<p>{t("Расход сейчас · 0 ex","Spend now · 0 ex")} · {reason}</p>}
    <details>
      <summary className="cursor-pointer text-[#edc580]">{t("Сравнить маршруты","Compare routes")} · {data.rows.length}</summary>
      {visible.map(row)}
      {!!above.length&&<><p className="text-amber-200">{t("За пределами бюджета","Outside budget")}</p>{above.map(row)}</>}
      {data.truncated&&<p>{t("Поиск ограничен по времени.","Search time limit reached.")}</p>}
      <p>{t("При неизвестной цене промаха в основном расчёте выручка от него равна нулю. Условные веса требуют проверки.","Unpriced failures contribute zero proceeds. Verify approximate weights.")}</p>
    </details>
  </section>;
}
