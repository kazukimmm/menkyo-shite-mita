import type { Response } from "../result/model";

const TIMETABLE = "時刻表（GTFS）";

/** この答えのために調べたもの。結果に入っている数だけを出す */
export function basisItems(response: Response): string[] {
  const { data_as_of: data, region } = response.assumptions;
  const timetables = data.filter((d) => d.name.startsWith(TIMETABLE)).length;
  const places = new Set(response.errands.flatMap((e) => e.candidate_place_ids)).size;
  return [
    timetables > 0 ? `バスなどの時刻表 ${timetables}件` : null,
    region.handmade_rail ? "鉄道の時刻表と運賃" : null,
    places > 0 ? `行き先${places}か所への7日分の行き方` : null,
    response.legs.some((l) => l.elevation && l.elevation.length > 0) ? "歩く道の坂（標高）" : null,
    data.some((d) => d.name.startsWith("タクシー運賃")) ? "タクシーの公示運賃" : null,
    data.some((d) => d.name.startsWith("返納支援") && d.as_of) ? "住んでいる町の返納支援" : null,
  ].filter((x): x is string => x !== null);
}

export function BasisStrip({ response }: { response: Response }) {
  const items = basisItems(response);
  return (
    <section className="basis-strip" aria-labelledby="basis-title">
      <h3 id="basis-title">この答えのために調べたもの</h3>
      <ul>
        {items.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ul>
    </section>
  );
}
