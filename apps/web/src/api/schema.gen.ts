// このファイルは自動生成です。手で直さないでください。
// 正本: packages/contracts/openapi.yaml → 作り直し: make generate
export interface paths {
    "/geocode": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * 住所の文字列から候補を探す
         * @description 住所の文字列（一部でもよい）から、住所・緯度・経度の候補を返す。入力の文字列はログに出さない。
         */
        get: operations["geocode"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/places": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * 近くの行き先
         * @description 指定した地点から近い順に、行き先（病院・スーパーなど）を種類ごとに返す。
         */
        get: operations["listPlaces"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/rehearsal": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * 車なしの1週間を計算する
         * @description 住所（緯度経度）・いつもの用事と頻度・歩ける条件から、公共交通の時刻表で「車なしの1週間」を再現する。
         *     場所は約 25m の升目に丸めて計算し、同じ升目・同じ条件の結果は使い回す。
         *     結果が出るまで返事をしない（順番待ちを含む）。すぐ終わる計算とデモ住所に使う。
         *     時間のかかる計算は POST /rehearsal/jobs を使う。
         */
        post: operations["runRehearsal"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/rehearsal/jobs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * 計算を受け付ける
         * @description すぐに job_id を返す。計算は順番に進むので、GET /rehearsal/jobs/{job_id} で様子を見る。
         *     同じ条件の結果が残っていれば、最初から status=done と結果を返す。
         */
        post: operations["createRehearsalJob"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/rehearsal/jobs/{job_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * 計算の様子と結果
         * @description 回数制限には数えない。終わった計算は 10 分ほどで消える（消えたら 404。もう一度受け付ける）。
         */
        get: operations["getRehearsalJob"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/demos": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * 見本の住所の一覧
         * @description 公共の場所だけ。使っているデータの版に入っていなければ空。
         */
        get: operations["listDemos"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/feeds": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * 時刻表の一覧（使っているもの・対象外のもの）
         * @description 計算に使う週より前に有効期限が切れる時刻表は取り込まず、expired として返す。
         */
        get: operations["listFeeds"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/support": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * 返納支援の一覧
         * @description 市町村の返納支援と、県全域の返納支援を、出典（URL）と時点つきで返す。
         */
        get: operations["listSupport"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * 生存確認と設定の状態
         * @description 起動していれば 200。外部とつながる各部分が偽物か本物かも返す。
         *     経路エンジン（OTP）を選んでいるのに繋がらないあいだは status=degraded（計算ができないか、偽物で動いている）。
         */
        get: operations["getHealth"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        ErrorResponse: {
            detail: string;
        };
        ValidationErrorResponse: {
            detail: components["schemas"]["ValidationErrorItem"][];
        };
        ValidationErrorItem: {
            /** @description 正しくない項目の場所（例 ["body", "errands", 0, "times_per_week"]） */
            loc: (string | number)[];
            msg: string;
            type: string;
        };
        /**
         * @description community_center = 公民館・市民会館・コミュニティセンターなど / senior_center = 老人福祉センター・老人憩の家など
         * @enum {string}
         */
        PlaceCategory: "hospital" | "clinic" | "supermarket" | "city_office" | "pharmacy" | "community_center" | "senior_center" | "other";
        /** @enum {string} */
        Weekday: "mon" | "tue" | "wed" | "thu" | "fri" | "sat" | "sun";
        /** @description 時間帯（例 08:30〜12:00） */
        TimeWindow: {
            start: string;
            end: string;
        };
        GeocodeResponse: {
            candidates: components["schemas"]["GeocodeCandidate"][];
        };
        GeocodeCandidate: {
            label: string;
            lat: number;
            lon: number;
            /** @description 出典 */
            source: string;
            /** @description 架空のサンプル（SAMPLE）か */
            is_sample: boolean;
        };
        PlacesResponse: {
            /** @description 種類ごとに近い順 */
            places: components["schemas"]["PlaceOut"][];
        };
        PlaceOut: {
            id: string;
            category: components["schemas"]["PlaceCategory"];
            name: string;
            lat: number;
            lon: number;
            /** @description 指定した地点からの直線距離 */
            distance_m: number;
            municipality_code: string;
            default_stay_minutes: number;
            /** @description 曜日ごとの行ける時間帯。書いていない曜日は休み。null は「不明」 */
            open_windows: {
                [key: string]: components["schemas"]["TimeWindow"][];
            } | null;
            source: string;
            is_sample: boolean;
        };
        SupportResponse: {
            municipality_code: string;
            /** @description 分からなければ null */
            municipality_name: string | null;
            /** @description 支援の表が未入力（1件もない）か */
            table_empty: boolean;
            /** @description 要確認の支援を含むか */
            needs_review: boolean;
            /** @description 架空のサンプル（SAMPLE）の支援を含むか */
            is_sample: boolean;
            rules: components["schemas"]["SupportRuleOut"][];
        };
        /** @enum {string} */
        SupportType: "percent_off" | "half_fare" | "full_exemption" | "pass_discount" | "special_fare" | "annual_voucher" | "one_time_voucher" | "ticket" | "fee_subsidy" | "unknown";
        /** @enum {string} */
        TransportMode: "bus" | "train" | "tram" | "taxi" | "demand" | "ferry" | "other";
        /** @enum {string} */
        ValueUnit: "percent" | "yen" | "count" | "none";
        SupportConditionsOut: {
            min_age: number | null;
            residence_required: boolean | null;
            needs_driving_history_certificate: boolean | null;
            other: string | null;
        };
        SupportRuleOut: {
            support_id: string;
            municipality_code: string;
            /** @description 県全域の支援か */
            is_prefecture_wide: boolean;
            provider: string;
            modes: components["schemas"]["TransportMode"][];
            type: components["schemas"]["SupportType"];
            area_label: string;
            service_names: string[];
            value_unit: components["schemas"]["ValueUnit"];
            value_min: number | null;
            value_max: number | null;
            conditions: components["schemas"]["SupportConditionsOut"];
            how_to_apply: string;
            needs_review: boolean;
            review_note: string;
            /** @description 出典 */
            source_url: string;
            /**
             * Format: date
             * @description 時点（出典を確かめた日）
             */
            as_of: string | null;
            is_sample: boolean;
        };
        RehearsalRequest: {
            home: components["schemas"]["GeoPoint"];
            errands: components["schemas"]["Errand"][];
            walk: components["schemas"]["WalkPreference"];
            age_group: components["schemas"]["AgeGroup"];
            /** @description 家族が送迎できる曜日。この曜日の用事は、公共交通で行けるときも家族の車を使う */
            family_pickup_days?: components["schemas"]["Weekday"][];
        };
        GeoPoint: {
            lat: number;
            lon: number;
        };
        /** @description いつもの用事 */
        Errand: {
            category: components["schemas"]["PlaceCategory"];
            /**
             * @description 1週間に行く回数。weekdays で曜日を決めているときは使わない（その曜日の数だけ行く）
             * @default 1
             */
            times_per_week?: number;
            /** @description 行き先を決めているときの ID（/places の id）。省略すると近い候補から選ぶ */
            place_id?: string | null;
            /** @description 用事にかかる時間（分）。省略すると行き先のふつうの滞在時間 */
            stay_minutes?: number | null;
            /** @description 用事をしたい時間帯 */
            window?: components["schemas"]["TimeWindow"] | null;
            /**
             * @description 行く曜日を決めているとき（例：月曜と木曜）。1週間の予定には、この曜日すべてに1回ずつ入れる。
             *     行き先が開いていない曜日は入れず、unassigned に数える。省略すると、行きやすい曜日に割り当てる
             */
            weekdays?: components["schemas"]["Weekday"][] | null;
        };
        WalkPreference: {
            /** @description 片道に歩ける距離の合計（m） */
            max_meters: number;
            /**
             * @description 急な坂を避けるか
             * @default false
             */
            avoid_steep?: boolean;
        };
        /** @enum {string} */
        AgeGroup: "under_65" | "65_74" | "75_84" | "85_plus";
        RehearsalResponse: {
            /** @description 区間（徒歩・バス・タクシーなど）。ほかの項目からは leg_ids で指す */
            legs: components["schemas"]["LegOut"][];
            errands: components["schemas"]["ErrandOut"][];
            /** @description 基準週の7日（月〜日） */
            week: components["schemas"]["DayPlanOut"][];
            week_cost: components["schemas"]["WeekCostOut"];
            /** @description 1回だけもらえる補助（1週間の交通費には入れない）。金額が分からないものは todo だけに出す */
            one_time_supports: components["schemas"]["OneTimeSupportOut"][];
            family_burden: components["schemas"]["FamilyBurdenOut"];
            todo: components["schemas"]["TodoOut"][];
            /** @description 条件を1つだけ変えると良くなる案（同じ計算で確かめたもの）。すすめる順。良くなる案が無ければ空 */
            options: components["schemas"]["OptionOut"][];
            assumptions: components["schemas"]["AssumptionsOut"];
        };
        /**
         * @description timetable = 用事の曜日や時刻をバスや列車に合わせる / walk_more = もう少し歩く / allow_steep = 急な坂も歩く
         * @enum {string}
         */
        OptionKind: "timetable" | "walk_more" | "allow_steep";
        /** @description 片道で、はじめに乗る便 */
        RideOut: {
            mode: components["schemas"]["LegMode"];
            route_name: string | null;
            /** @description 乗る停留所か駅 */
            stop_name: string;
            /** Format: date-time */
            departs_at: string;
        };
        /** @description 案で変わる用事1回分。いつ、どの便で行って帰るか */
        OptionChangeOut: {
            errand_id: string;
            category: components["schemas"]["PlaceCategory"];
            from_weekday: components["schemas"]["Weekday"];
            /** @description 変えた後の曜日（時刻だけを変えるなら from_weekday と同じ） */
            weekday: components["schemas"]["Weekday"];
            place_name: string;
            /** @description 歩いて行けるなら null */
            outbound_ride: components["schemas"]["RideOut"] | null;
            return_ride: components["schemas"]["RideOut"] | null;
            /** Format: date-time */
            leaves_home_at: string;
            /** Format: date-time */
            arrives_at: string;
            /** Format: date-time */
            back_home_at: string;
        };
        /** @description 公共交通で行けるようにする案と、そのときの結果。家族・タクシーに頼む案や回数を減らす案は出さない */
        OptionOut: {
            kind: components["schemas"]["OptionKind"];
            /** @description 変わる用事（timetable のとき） */
            changes: components["schemas"]["OptionChangeOut"][];
            walk_meters: number | null;
            request: components["schemas"]["RehearsalRequest"];
            outcome: components["schemas"]["OutcomeOut"];
        };
        /** @description 1週間の結果の要点 */
        OutcomeOut: {
            /** @description 行きも帰りも、公共交通と徒歩か、家族の車で行ける回数（1週間） */
            reachable: number;
            /** @description 1週間に行きたい回数（入れられなかった分も数える） */
            total: number;
            yen_with_support: number;
            yen_without_support: number;
            /** @description 1週間のタクシーの回数（片道） */
            taxi_trips: number;
            /** @description 1週間の家族の送迎の回数（片道） */
            pickups: number;
        };
        /** @enum {string} */
        LegMode: "WALK" | "BUS" | "RAIL" | "TRAM" | "FERRY" | "TAXI";
        /**
         * @description GREEN = 行きも帰りも公共交通と徒歩で行ける / YELLOW = 片道だけ / RED = どちらも行けない / FAMILY = 家族が送れる日なので行きも帰りも家族の車（week の用事だけに付く）
         * @enum {string}
         */
        Status: "GREEN" | "YELLOW" | "RED" | "FAMILY";
        /** @enum {string} */
        ReasonCode: "NO_RETURN_TRIP" | "TOO_STEEP" | "TOO_FAR_WALK" | "NO_SERVICE_THAT_DAY" | "NO_OUTBOUND_TRIP" | "PLACE_CLOSED";
        /**
         * @description transit = 公共交通と徒歩 / family = 家族の送迎 / taxi = タクシー
         * @enum {string}
         */
        TravelBy: "transit" | "family" | "taxi";
        LegOut: {
            id: string;
            mode: components["schemas"]["LegMode"];
            from_name: string;
            to_name: string;
            /** Format: date-time */
            start_time: string;
            /** Format: date-time */
            end_time: string;
            /** @description 道のり。fare_estimated の区間は、直線距離から見積もった値 */
            distance_m: number;
            /** @description エンコード済みポリライン（精度 1e-5）。fare_estimated の区間は空 */
            geometry: string;
            /** @description 路線名（バス・電車のとき） */
            route_name: string | null;
            /** @description 支援なしの運賃。分からなければ null */
            fare_yen: number | null;
            /** @description 車の道がつながらないタクシーの区間。直線距離から見積もった概算（時間・道のりも）。画面に「概算」と出す */
            fare_estimated: boolean;
            /** @description 運賃表から引いた鉄道の区間の内訳（会社ごと）。fare_yen はこの合計。ほかの区間は空 */
            fare_parts: components["schemas"]["FarePartOut"][];
            /** @description 前の列車から通しの運賃にした区間。運賃は前の区間に入れてある（特急料金だけが残ることがある） */
            fare_with_previous: boolean;
            /** @description この区間に乗る前の待ち時間（分）。前の区間の到着から数える。帰りの最初の区間は用事が終わってから、行きの最初の区間は 0 */
            wait_minutes: number;
            /** @description 徒歩で標高があるとき、[始まりからの距離 m, 標高 m] の並び。無ければ null */
            elevation: number[][] | null;
            steep_sections: components["schemas"]["SteepSectionOut"][];
        };
        FarePartOut: {
            from_name: string;
            to_name: string;
            /** @description 運賃（特急料金を含まない） */
            fare_yen: number;
            /** @description 自由席特急料金（特急に乗らなければ 0） */
            express_fee_yen: number;
            /** @description 運賃表に「要確認」とある区間。画面に小さく「要確認」と出す */
            needs_review: boolean;
        };
        SteepSectionOut: {
            /** @description 区間の始まりからの距離 */
            start_m: number;
            end_m: number;
            /** @description いちばん急なところの勾配（上りが正） */
            max_grade_percent: number;
            /** @description この範囲の平均の勾配 */
            grade_percent: number;
        };
        ErrandOut: {
            errand_id: string;
            category: components["schemas"]["PlaceCategory"];
            /** @description 基準週に入れる回数 */
            times_per_week: number;
            /** @description 判定に使った行き先。見つからなければ null */
            place: components["schemas"]["ErrandPlace"] | null;
            candidate_place_ids: string[];
            /** @description 曜日ごとの判定（行き先が休みの日は available=false） */
            days: components["schemas"]["ErrandDay"][];
            /** @description 1週間の予定に入れた日 */
            assigned_dates: string[];
            /** @description 上限などで1週間に入れられなかった回数 */
            unassigned: number;
            /** @description 行きも帰りも公共交通と徒歩で行ける曜日と、その時刻（時間帯の希望は外して探す）。いまの予定で全部行ける用事は空 */
            transit_days: components["schemas"]["TransitDayOut"][];
        };
        TransitDayOut: {
            weekday: components["schemas"]["Weekday"];
            place_name: string;
            /** Format: date-time */
            leaves_home_at: string;
            /** Format: date-time */
            back_home_at: string;
            /** @description 往復の運賃（返納の割引を使う前） */
            fare_yen: number;
            fare_unknown: boolean;
            walk_distance_m: number;
            wait_minutes: number;
        };
        ErrandPlace: {
            id: string;
            name: string;
            /** @description 自宅からの直線距離 */
            distance_m: number;
            lat: number;
            lon: number;
        };
        ErrandDay: {
            /** Format: date */
            date: string;
            weekday: components["schemas"]["Weekday"];
            /** @description 行き先が開いていて用事ができる日か */
            available: boolean;
            status: components["schemas"]["Status"];
            reasons: components["schemas"]["ReasonCode"][];
            /** Format: date-time */
            errand_start: string | null;
            /** Format: date-time */
            errand_end: string | null;
            /** @description 行きの代表の経路（公共交通と徒歩で行けないときは空） */
            outbound_leg_ids: string[];
            /** @description 帰りの代表の経路（公共交通と徒歩で帰れないときは空） */
            return_leg_ids: string[];
        };
        DayPlanOut: {
            /** Format: date */
            date: string;
            weekday: components["schemas"]["Weekday"];
            /** @description 家族が送迎できる日か */
            family_pickup: boolean;
            /** @description その日の用事（時刻の順） */
            visits: components["schemas"]["VisitOut"][];
        };
        VisitOut: {
            errand_id: string;
            category: components["schemas"]["PlaceCategory"];
            place_id: string;
            place_name: string;
            status: components["schemas"]["Status"];
            reasons: components["schemas"]["ReasonCode"][];
            /** Format: date-time */
            errand_start: string;
            /** Format: date-time */
            errand_end: string;
            outbound: components["schemas"]["TripOut"];
            return_trip: components["schemas"]["TripOut"];
        };
        /** @description 片道の行き方 */
        TripOut: {
            by: components["schemas"]["TravelBy"];
            /** @description 区間（家族の送迎のときは空） */
            leg_ids: string[];
            /**
             * Format: date-time
             * @description 出発（家族の送迎のときは null）
             */
            start_time: string | null;
            /** Format: date-time */
            end_time: string | null;
            /** @description 支援なしの運賃のうち、分かる区間の合計。fare_unknown のときは実際はこれより高い */
            fare_yen: number;
            /** @description 運賃が分からない区間（fare_yen が null の区間）を含む。画面に「運賃不明」と出す */
            fare_unknown: boolean;
            walk_distance_m: number;
            /** @description 乗り継ぎなどの待ち時間の合計 */
            wait_minutes: number;
        };
        /**
         * @description この1週間の移動費（予定に入れた分をそのまま足した額。月には直さない）。
         *     年間の利用券は、1週間分に割った額だけ引く。
         *     items の yen を全部足すと with_support、kind=fare だけを足すと without_support になる。
         *     運賃が分からない区間は 0 円とせず、どの額にも入れない（fare_unknown_leg_ids に並べる）。
         */
        WeekCostOut: {
            without_support: number;
            with_support: number;
            items: components["schemas"]["CostLine"][];
            taxi: components["schemas"]["TaxiSummaryOut"];
            high_cost: components["schemas"]["HighCostOut"];
            /** @description 運賃が分からない区間を含む。with_support・without_support は分かる区間だけの額で、実際はこれより高い */
            fare_unknown: boolean;
            /** @description 運賃が分からない区間（公共交通。予定に入れたもの） */
            fare_unknown_leg_ids: string[];
        };
        OneTimeSupportOut: {
            support_id: string;
            label: string;
            yen: number;
        };
        /** @description タクシー代の内訳（支援を使う前）。タクシーを使わなければ rides は空 */
        TaxiSummaryOut: {
            rides: components["schemas"]["TaxiRideOut"][];
            /** @description 片道を1回と数えた、1週間の回数 */
            trips: number;
            /** @description そのうち、車の道のりが分からず、直線距離から見積もった回数 */
            estimated_trips: number;
        };
        /** @description 同じ行き先・同じ運賃のタクシー。trips × yen_per_trip が1週間の額 */
        TaxiRideOut: {
            /** @description 家との間を乗る行き先 */
            place_name: string;
            trips: number;
            yen_per_trip: number;
            distance_km: number;
            /** @description 直線距離から見積もった道のりか */
            estimated: boolean;
            leg_ids: string[];
        };
        /** @description 1週間の費用が threshold_yen 以上のときに出す理由。支援なしの額が届かなければ reason は null */
        HighCostOut: {
            threshold_yen: number;
            reason: string | null;
        };
        CostLine: {
            /**
             * @description fare = 運賃（支援なし） / support = 支援で安くなった額（yen は負）
             * @enum {string}
             */
            kind: "fare" | "support";
            /** @enum {string} */
            category: "transit" | "taxi";
            label: string;
            yen: number;
            /** @description この額のもとになった区間 */
            leg_ids: string[];
            support_id: string | null;
        };
        /** @description 家族の車かタクシーを使う片道の、1週間の回数 */
        FamilyBurdenOut: {
            /** @description 家族の送迎（片道）の回数 */
            pickups: number;
            /** @description タクシー（片道）の回数 */
            taxi_trips: number;
            /** @description 家族の車かタクシーを使う片道の回数（送迎＋タクシー） */
            one_ways: number;
            /** @description 送迎を入れた日 */
            family_days: string[];
        };
        /**
         * @description get_certificate = 運転経歴証明書を受け取る / apply_support = 支援を申し込む /
         *     check_support = 支援を確かめる / alternative_place = 別の行き先を考える /
         *     check_on_demand = 予約して乗る乗り物（計算に入っていない）が使えるか確かめる
         * @enum {string}
         */
        TodoKind: "get_certificate" | "apply_support" | "check_support" | "alternative_place" | "check_on_demand";
        TodoOut: {
            kind: components["schemas"]["TodoKind"];
            title: string;
            detail: string;
            /** @description なぜこれが出たか（例「○○町にお住まいのため」） */
            reason: string | null;
            /** @description 支援の内容を確認中か（確認中のものは金額の計算に使わない） */
            needs_review: boolean;
            support_id: string | null;
            errand_id: string | null;
            place_id: string | null;
            source_url: string | null;
        };
        /**
         * @description waiting=順番待ち / running=計算中 / done=完了 / failed=失敗
         * @enum {string}
         */
        JobStatus: "waiting" | "running" | "done" | "failed";
        /** @description 計算の進み具合 */
        JobProgress: {
            /** @description 調べ終わった行き先の数 */
            done: number;
            /** @description 調べる行き先の数（まだ決まっていなければ 0） */
            total: number;
            /** @description 全体の進み（経路の問い合わせの数で数える） */
            percent: number;
        };
        RehearsalJob: {
            job_id: string;
            status: components["schemas"]["JobStatus"];
            /** @description 順番待ちの何番目か（1 から）。待っていなければ null */
            position: number | null;
            progress: components["schemas"]["JobProgress"];
            /** @description 結果（status=done のときだけ） */
            result: components["schemas"]["RehearsalResponse"] | null;
            /** @description 失敗の理由（status=failed のときだけ） */
            error: string | null;
        };
        DemosResponse: {
            demos: components["schemas"]["DemoHomeOut"][];
        };
        /** @description 見本の住所1つ（入力の画面で選べる家の場所） */
        DemoHomeOut: {
            home_id: string;
            label: string;
            /** @description label の読みがな（分からなければ空） */
            reading: string;
            /** @description 市町村の名前（分からなければ空） */
            municipality: string;
            /** @description 市町村の名前の読みがな（分からなければ空） */
            municipality_reading: string;
            address: string;
            /** @description 結果のひとこと（無ければ空） */
            expected: string;
            is_sample: boolean;
            /** @description 前もって計算した結果があり、POST /rehearsal がすぐ返るか */
            ready: boolean;
            request: components["schemas"]["RehearsalRequest"];
            /** @description 前もって計算した結果の要点（ready でなければ null） */
            outcome: components["schemas"]["OutcomeOut"] | null;
        };
        /** @description 計算の前提 */
        AssumptionsOut: {
            region: components["schemas"]["RegionSummary"];
            base_week: components["schemas"]["BaseWeekOut"];
            /** @description 使った計算の設定値（config/rehearsal.yaml） */
            settings: {
                [key: string]: unknown;
            };
            /** @description 使ったデータの時点 */
            data_as_of: components["schemas"]["DataAsOf"][];
            /** @description 外部とつながる各部分で、実際に使ったもの */
            components: components["schemas"]["ComponentUse"][];
            /** @description 偽物で動いた部品（例 "routing=fake"） */
            fake_components: string[];
            /** @description 架空のサンプル（SAMPLE）のデータを使ったか */
            uses_sample_data: boolean;
            /** @description 画面に出す注意（例「サンプルデータで表示中」）。無ければ null */
            notice: string | null;
            /** @description 要確認の支援 */
            needs_review_support_ids: string[];
            /** @description 家の近くにある、時刻表が無く計算に入っていない鉄道の駅の名前（鉄道の名前は region.uncovered_rail）。無ければ null */
            near_uncovered_station: string | null;
            /** @description 計算の決めごとと注意（文章） */
            notes: string[];
        };
        BaseWeekOut: {
            /** Format: date */
            start: string;
            /** Format: date */
            end: string;
            /** @description 祝日などで飛ばした週 */
            skipped: components["schemas"]["SkippedWeekOut"][];
            /** @description 時刻表の運行日を見て選んだか */
            uses_service_calendar: boolean;
        };
        SkippedWeekOut: {
            /** Format: date */
            monday: string;
            reason: string;
        };
        FeedsResponse: {
            feeds: components["schemas"]["FeedOut"][];
        };
        /**
         * @description expired は、計算に使う週より前に期限が切れるので対象外
         * @enum {string}
         */
        FeedStatus: "used" | "expired";
        FeedOut: {
            id: string;
            name: string;
            status: components["schemas"]["FeedStatus"];
            /** Format: date */
            valid_from: string | null;
            /** Format: date */
            valid_to: string | null;
            is_sample: boolean;
        };
        DataAsOf: {
            name: string;
            /**
             * Format: date
             * @description データの時点（分からなければ null）
             */
            as_of: string | null;
            version: string | null;
            /**
             * Format: date
             * @description 有効な期間の始まり（時刻表など）
             */
            valid_from: string | null;
            /** Format: date */
            valid_to: string | null;
            is_sample: boolean;
        };
        ComponentUse: {
            /** @description data / routing / geocoder / support_rules / storage */
            name: string;
            active: string;
            is_fake: boolean;
        };
        HealthResponse: {
            /** @enum {string} */
            status: "ok" | "degraded";
            region: components["schemas"]["RegionSummary"];
            components: components["schemas"]["Components"];
            api_keys: components["schemas"]["ApiKeys"];
            /** @description 空欄（未設定）で既定値を使っている環境変数の名前 */
            unset: string[];
            /** @description 読み込んだ各データの件数と注意書き（例：返納支援ルール 0件「支援ルール0件（未入力）」） */
            datasets: components["schemas"]["DatasetStatus"][];
            /** @description DATA_MODE=real のときに使う部品の一覧（実装済みか・データがあるか） */
            real_parts: components["schemas"]["RealPart"][];
            /** @description 骨組みのまま（未実装）の部品のクラス名。設定で選んでいなくても出す。空なら全部実装済み */
            unimplemented: string[];
        };
        /** @description DATA_MODE=real のときに使う部品1つの状態 */
        RealPart: {
            name: string;
            /** @description 使う実装のクラス名 */
            adapter: string;
            /** @description 実装済みか（false は骨組みのまま） */
            implemented: boolean;
            /** @description データがあるか。件数では分からないもの（外の住所検索・経路計算・置き場）は null */
            has_data: boolean | null;
            note: string | null;
        };
        DatasetStatus: {
            name: string;
            /** @description 読めた件数。読めない・まだ作っていないときは null */
            count: number | null;
            /** @description 注意書き（未入力・要確認・読めない理由など） */
            note: string | null;
            /** @description 要確認のデータを含むか（画面に「要確認の支援を含む」と出す） */
            needs_review: boolean;
            /** @description 架空のサンプル（SAMPLE）か */
            is_sample: boolean;
        };
        RegionSummary: {
            id: string;
            name: string;
            timezone: string;
            /** @description 計算に入っていない鉄道の名前（例「JR・○○鉄道」）。無いか、注記を出さない設定なら null */
            uncovered_rail: string | null;
            /** @description 公開されていないため、人が手で作った鉄道の時刻表・運賃の説明と出典。無ければ null。null でなければ、uncovered_rail は一部の鉄道だけ */
            handmade_rail: components["schemas"]["HandmadeRailOut"] | null;
        };
        HandmadeRailOut: {
            text: string;
            /** @description 駅の位置の出典 */
            station_attribution: string | null;
            sources: components["schemas"]["DataSourceOut"][];
        };
        DataSourceOut: {
            operator: string;
            title: string;
            /** @description 改正日（分からなければ空） */
            revised: string;
            url: string;
            /** @description この資料から作った部分（書いていなければ空） */
            used_for: string;
        };
        /** @description 外部とつながる各部分の状態 */
        Components: {
            data: components["schemas"]["ComponentStatus"];
            routing: components["schemas"]["ComponentStatus"];
            geocoder: components["schemas"]["ComponentStatus"];
            support_rules: components["schemas"]["ComponentStatus"];
            storage: components["schemas"]["ComponentStatus"];
        };
        ComponentStatus: {
            /** @description 切り替えに使う環境変数の名前 */
            setting: string;
            /** @description 設定で選ばれた値 */
            selected: string;
            /** @description 実際に使っている値（必要な値が無ければ偽物に戻る） */
            active: string;
            /** @description 偽物（サンプル）で動いているか */
            is_fake: boolean;
            /** @description 選んだ本物が使えず偽物に戻したときの理由 */
            warning: string | null;
        };
        /** @description 鍵が設定済みかどうか（値は返さない） */
        ApiKeys: {
            ODPT_API_KEY: boolean;
            REINFOLIB_API_KEY: boolean;
        };
    };
    responses: {
        /** @description 必要なデータがまだ取り込まれていない（DATA_MODE=real で pipeline を動かす前） */
        DataNotReady: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["ErrorResponse"];
            };
        };
        /** @description 同じ接続元からの呼び出しが多すぎる（RATE_LIMIT_PER_5_MINUTES）。Retry-After に待つ秒数 */
        TooManyRequests: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["ErrorResponse"];
            };
        };
        /** @description 入力が正しくない・上限を超えている・対象地域の外（入力の値は返さない） */
        ValidationError: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["ValidationErrorResponse"];
            };
        };
    };
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    geocode: {
        parameters: {
            query: {
                /** @description 住所の文字列 */
                q: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description 候補（見つからなければ空） */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GeocodeResponse"];
                };
            };
            422: components["responses"]["ValidationError"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    listPlaces: {
        parameters: {
            query: {
                lat: number;
                lon: number;
                /** @description 行き先の種類。省略するとすべての種類 */
                category?: components["schemas"]["PlaceCategory"];
                /** @description 探す範囲（直線距離 m）。省略すると計算の設定（candidate_max_distance_m） */
                radius_m?: number;
                /** @description 種類ごとの最大件数 */
                limit?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description 近い順の行き先 */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PlacesResponse"];
                };
            };
            422: components["responses"]["ValidationError"];
            429: components["responses"]["TooManyRequests"];
            503: components["responses"]["DataNotReady"];
        };
    };
    runRehearsal: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RehearsalRequest"];
            };
        };
        responses: {
            /** @description 計算の結果 */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RehearsalResponse"];
                };
            };
            422: components["responses"]["ValidationError"];
            429: components["responses"]["TooManyRequests"];
            /** @description 計算できない（経路計算エンジンが使えない・データがまだ取り込まれていない・順番待ちがいっぱい） */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    createRehearsalJob: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RehearsalRequest"];
            };
        };
        responses: {
            /** @description 受け付けた */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RehearsalJob"];
                };
            };
            422: components["responses"]["ValidationError"];
            429: components["responses"]["TooManyRequests"];
            /** @description 順番待ちがいっぱいで受け付けられない（Retry-After に待つ秒数）・データがまだ取り込まれていない */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    getRehearsalJob: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                job_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description 計算の様子 */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RehearsalJob"];
                };
            };
            /** @description その計算は無い（消えたか、API が再起動した） */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            422: components["responses"]["ValidationError"];
        };
    };
    listDemos: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description 見本の住所 */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DemosResponse"];
                };
            };
            429: components["responses"]["TooManyRequests"];
        };
    };
    listFeeds: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description 時刻表の一覧 */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FeedsResponse"];
                };
            };
            429: components["responses"]["TooManyRequests"];
        };
    };
    listSupport: {
        parameters: {
            query: {
                /** @description 全国地方公共団体コード（検査数字なしの5桁） */
                municipality_code: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description 返納支援の一覧 */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SupportResponse"];
                };
            };
            422: components["responses"]["ValidationError"];
            429: components["responses"]["TooManyRequests"];
            503: components["responses"]["DataNotReady"];
        };
    };
    getHealth: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description 起動している */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HealthResponse"];
                };
            };
        };
    };
}
