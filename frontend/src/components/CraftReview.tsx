import type { CraftRisk, CraftBranch, CraftResult, CraftSimulation } from "@/lib/api";
import { material } from "./CraftCalculator";

function number(n:number, ru:boolean) {
  return n.toLocaleString(ru?"ru":"en",{maximumFractionDigits:4, maximumSignificantDigits:3});
}

export function Risk({data:d,ru}:{data?:CraftRisk; ru:boolean}) {
  if (!d) return null;
  const t=(a:string,b:string)=>ru?a:b;
  const ex=(x:number)=>number(x,ru)+" ex";
  const signed=(x:number)=>(x>0?"+":"")+ex(x);
  const title=ru?{low:"Низкий риск",moderate:"Умеренный риск",high:"Высокий риск"}[d.risk]:d.risk+" risk";
  return <div className="mt-1 space-y-0.5 text-[11px] leading-snug text-[#d9c4b1]" data-craft-risk={d.risk}>
    <p><b className={d.risk==="high"?"text-rose-300":"text-[#f6cf84]"}>{title}</b> · {t("можно потерять до","up to")} {ex(d.exposure)} {t("с учётом вещи","at stake incl. item")}</p>
    <p>{t("Цена известна для","Prices cover")} {number(100*d.coverage,ru)}% {t("исходов","of outcomes")}</p>
    {d.required!=null && d.half!=null && d.retained!=null && <>
      {d.miss!=null && <p>{t("При промахе по истории","Historical miss value")} ≈ {ex(d.miss)}</p>}
      <p className="text-[#a8cef2]">{d.required>0
        ? t("Для окупаемости остальные исходы нужно продавать в среднем за ","Break even if other outcomes average ")+
          (Math.ceil(d.required*100-1e-9)/100).toLocaleString(ru?"ru":"en",{maximumFractionDigits:2})+" ex"
        : t("Расходы покрываются даже при нулевой выручке от остальных исходов.","Costs covered even with zero proceeds from other outcomes.")}</p>
      <details>
        <summary className="cursor-pointer text-[#edc580]">{t("Если промах удастся продать","Reselling a miss")}</summary>
        {[0,d.base/2,d.base].map((v,i)=><div key={i} className="flex justify-between gap-1">
          <span>{t("За ","For ")}{ex(v)}</span><span>{t("в среднем","mean")} {signed([d.zero,d.half!,d.retained!][i])}</span>
        </div>)}
        <p>{t("Это сценарии. Суммы в ex показывают эквивалент, покупатель не гарантирован.","Equivalent values only. A buyer is not guaranteed.")}</p>
      </details>
    </>}
  </div>;
}

export function Branches({rows,sim,ru}:{rows:CraftBranch[];sim:CraftSimulation;ru:boolean}) {
  const t=(a:string,b:string)=>ru?a:b;
  const ex=(v:number)=>number(v,ru)+" ex";
  return <div className="mt-1 space-y-1">
    {rows.map(r=><div key={r.goal} className="border-l border-[#986431] pl-2">
      <p>{sim.goals[r.goal].label} · {number(100*r.chance,ru)}%</p>
      {r.unit ? <>
        <p className="text-[#f5cd86]">{t("Далее","Next")} · {material(r.unit,ru)} · {ex(r.cost)}</p>
        <p>{t("После расходов","After costs")} ≈ {ex(r.net)} · {t("продажа сейчас","sell now")} {r.sell==null?"—":ex(r.sell)}</p>
        <details><summary className="cursor-pointer text-[#a8cef2]">{t("После этого шага","After this step")}</summary>
          <Branches rows={r.children} sim={sim} ru={ru}/>
          {!!r.omitted && <p>+ {r.omitted} {t("в расчёте","included")}</p>}
        </details>
      </> : <p className="text-emerald-300">{t("Стоп. Продать","Stop and sell")} ≈ {ex(r.sell!)}</p>}
    </div>)}
  </div>;
}

export function CraftReview({result,ru}:{result:CraftResult; ru:boolean}) {
  const q=result.review;
  if (!q) return null;
  const t=(a:string,b:string)=>ru?a:b;
  const names:Record<string,string>={
    graded:t("Улучшенные сферы","Graded orbs"), omen:t("Предзнаменования","Omens"),
    essence:t("Сущности","Essences"), catalyst:t("Катализаторы","Catalysts"), vaal:t("Осквернение","Corruption"),
    fracture:t("Раскол","Fracture"), rune:t("Руны","Runes"), forge:t("Наковальня","Forge"), abyss:t("Бездна","Abyss"),
  };
  const reasons:Record<string,string>={
    NORMAL:t("Нужна обычная вещь","Normal only"), MAGIC:t("Нужна волшебная вещь","Magic only"), RARE:t("Нужна редкая вещь","Rare only"),
    upgrade:t("Нужна волшебная или редкая вещь","Magic or rare only"), locked:t("Изменения запрещены","Locked"),
    limited:t("У этой базы нет редкой версии","Cannot upgrade this base to rare"),
    level:t("Не подтверждён нужный уровень","Required level not verified"), full:t("Нет свободного места","No free slot"),
    affixes:t("Нужна проверка групп свойств","Affix groups need checking"), jewellery:t("Не подходит тип предмета","Incompatible base"),
    socket:t("Нет свободного гнезда","No empty socket"), rules:t("Нет полной проверки","Not fully verified"),
    four:t("Нужно минимум 4 свойства","At least four affixes required"),
    corrupted:t("Предмет уже осквернён","Already corrupted"), mirrored:t("Зеркальная копия","Mirrored"),
    unidentified:t("Сначала опознайте вещь","Identify first")
  };
  const count=q.methods.filter(m=>m.state==="available").length;
  return <section className="space-y-1 rounded border border-[#594026] bg-[#170e0b] p-2 text-xs">
    <details open={!count}>
      <summary className="cursor-pointer font-semibold text-[#edc580]">{t("Способы крафта","Craft methods")} · {t("доступно","available")} {count}/{q.methods.length}</summary>
      <p className="my-1 text-[#cbb5a1]">{result.source?.base} · ilvl {q.level??"?"}
        {q.prefixes!=null && ` · ${t("Префиксы","Prefixes")} ${q.prefixes} · ${t("Суффиксы","Suffixes")} ${q.suffixes}`}</p>
      {(["available","unverified","blocked"] as const).map(state=>{
        const rows=q.methods.filter(m=>m.state===state);
        if (!rows.length) return null;
        return <div key={state} className="mb-1">
          <b className={state==="available"?"text-emerald-300":"text-[#dcae74]"}>{state==="available"?t("Доступно","Available"):state==="blocked"?t("Недоступно","Unavailable"):t("Нужно проверить в игре","Verify in game")}</b>
          {rows.map(m=><div key={m.name} className="flex flex-wrap justify-between gap-x-1 border-t border-[#513721] py-1 text-[11px]">
            <span>{names[m.name]??material(m.name,ru)}{m.irreversible && state!=="blocked" && <span className="text-rose-300"> · {t("необратимо","irreversible")}</span>}</span>
            <span className="text-[#cbb5a1]">{m.reason?reasons[m.reason]:m.cost==null?t("Нет курса","No quote"):
              (m.variants>1?t("от ","from "):"")+number(m.cost,ru)+" ex"}</span>
          </div>)}
        </div>;
      })}
    </details>
    {q.versions?.length ? <p className="text-[10px] text-[#cbb5a1]">{q.versions.join(" · ")}</p>:null}
    {q.missing==null ? <p>{t("Полной таблицы нет. Шанс не подтверждён.","No verified weight table.")}</p>:
      q.missing>0 ? <p className="text-amber-200">{t("Известны веса","Known weights")} {q.known}/{q.known+q.missing}. {t("Проценты условны, только среди известных тиров.","Conditional on known tiers only.")}</p>:
      q.estimates>0 && <p>{t("Оценочные веса","Estimated weights")} · {q.estimates}</p>}
    {result.simulator && q.distribution.map(d=><details key={d.method}>
      <summary className="cursor-pointer text-[#edc580]">{material(result.simulator!.methods[d.method].units[0],ru)} · {t("одна попытка","one roll")}</summary>
      {d.top.map(([idx,p])=><p key={idx}>T{result.simulator!.goals[idx].tier} · {result.simulator!.goals[idx].label} · {number(100*p,ru)}%</p>)}
      {d.rest>1e-8 && <p>{t("Другие свойства","Other affixes")} · {number(100*d.rest,ru)}%</p>}
    </details>)}
  </section>;
}
