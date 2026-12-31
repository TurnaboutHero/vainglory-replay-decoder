# Tag 7 · what the stored counts can establish / 집계로 확인할 수 있는 범위

Run offline with paired, integrity-checked v1 summaries. No replay input is
needed. The first argument is a measurement export and the second the
independent direct aggregate for the same recording set.

```sh
python -IBS -X utf8 vg/analysis/tag7_bounds.py summary.json direct.json
```

One output row per sorted input key. The output contains no identifying key.
Exit 2 means withheld. Missing zero cells in sparse v1 scores are implicit
zeros only under that version's export contract. Verify both file digests
first. Matching trial digests check pairing, not authenticity. Do not combine
copies or unknown recordings as independent samples.

For pre-0452 0440/14 rows, let N be the population, T the count with the tag
bytes 00 07 at payload +4, and A the count with a valid, preceding roster
registration of the first four bytes in that section. Without a cross-tab,
the overlap is between max(0, A + T − N) and min(A, T).

A disjoint set of observed exact, immediate companions can be removed from
both margins. Each exact image has a distinct ordinal, with the same prefix as
its input and no intervening row. Bound the roster overlap separately inside
each disjoint input selector, then subtract its interval from A. No predicted
hits, misses or timer values enter this calculation. Apply the same overlap
bound to the smaller population. Report the full interval when it does not
collapse. A raw-time group is section-local. A repeated key is a byte match,
not evidence of one lifetime. No co-occurrence establishes actor semantics.

`roster_naive`와 `roster`는 각각 주변 합계만 쓴 경우와 서로 겹치지 않는
실제 관측 행을 분리한 경우다. 구간 양끝이 같을 때에만 해당 건수가 정해진다.
`other_roster_excluding_exact`의 분모는 `other`이고 나머지 구간의 분모는
`tag7`이다. `previous_both`는 바로 앞 행이 같은 기록 시각의 043E이면서
앞 네 바이트도 같은 경우의 보수적 범위다. `earlier_equal_0440`은 같은 시각에
같은 앞 네 바이트를 가진 0440이 먼저 관측된 범위다. 그 사이 제거·재사용을
구별하지 못한다. `empty`는 입력이 없다는 뜻이다. 행별 대응이나 플레이어의
실제 행동은 복원하지 않는다. 기존 디코더 출력은 변경하지 않는다.
