"""Validate the accepted replays, then freeze the M16 supervisor run inputs."""

import hashlib
import json
from itertools import accumulate
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "m16-work"
M15 = ROOT / "m15-work"
INTEGRATION = WORK / "integration"
EVIDENCE = WORK / "play/official-region11"
START = M15 / "official-chain/official-region10-replay/end.bin"
START_SHA = "c92bae8c3a6b26eac8af022c21ecb8fad90a6265c07050c9e432e6ef2d50646d"
ACTIONS = WORK / "official-chain/official-region11-actions.json"
M15_PLAN = M15 / "integration/outer-plan.json"
M15_FREEZE = M15 / "integration/outer-freeze.json"
M15_PERF = M15 / "results/m15-region10-20261130T015226221069178Z/perf/comparison.json"
M15_HANDOVER = M15 / "official-chain/official-region10-replay/end.bin"
FRAMES_PER_SAMPLE = 1792

# Action numbers in the accepted one-based browser log.
CONTACTS = {"01-11":1152, "01-34":2, "01-19":56, "01-35":484, "01-38":625, "01-39":847, "01-3a":1063}
CLIPS = [("Palace entry",1,2,{"01-34"}), ("Attendant restores the party",54,56,{"01-19"}),
         ("Guard corridor",484,488,{"01-35"}), ("Boss audience",846,848,{"01-39"}),
         ("Reward room",1062,1064,{"01-3a"}), ("Species 06 joins and story advances",1099,1100,{"01-3a","01-34"}),
         ("Settled capital endpoint",1149,1152,{"01-11"})]
APPROACHES = {"01-34":"initial","01-19":"frame-000168","01-35":"frame-033275","01-38":"frame-046124",
              "01-39":"frame-067120","01-3a":"frame-086724"}
ENDPOINT = dict(frame=93743,map="01-11",entry=8,cell=[11,28],story=28,bank=5,mode=0,
                currency=5301,dialogue=0,facing=0,script=0,banner=0,settled=True,
                DAA=["e6","52","be","33"], D2AC=["10","01"], D284=["06","01","07","01"],
                party=["02","17","24","6a","03","06"], hp=[0,0,0,21,30,40],questFlags=["0c","f7","c0"])

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def relative(path):
    return Path(path).relative_to(ROOT).as_posix()


def publish(name, data):
    target = INTEGRATION / name
    pending = target.with_suffix(".partial")
    pending.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(target)


def frame_count(actions):
    return sum(action[1] + action[2] for action in actions)


def endpoint_flags(path, observation):
    save = path.read_bytes()
    high = lambda address: 199440 + address - 0xff80
    work = lambda address: 147568 + address - 0xc000
    word = lambda address: int.from_bytes(save[high(address):high(address) + 2],
                                           "little", signed=True)
    x, y = observation["camera"]
    py, px, _, facing, *_ = observation["player"]
    return {**{k: observation[k] for k in ("frame", "map", "story", "bank", "mode", "dialogue")},
            "entry": save[high(0xff9c)], "facing": facing, "script": save[high(0xffd6)],
            "cell": [2*x + (word(0xffae) + px - 8)/16, 2*y + (word(0xffb0) + py - 16)/16],
            "daa": list(save[work(0xdaa1):work(0xdaa1) + 2]),
            "d284": list(save[work(0xd284):work(0xd284) + 2])}


def validate_replay(spec, action_count, total_frames, record_count, pinned):
    source, actions_file, result_file, frames_file = (
        ROOT / spec[key] for key in ("source", "actions", "result", "frames")
    )
    evidence = result_file.parent
    actions = read(actions_file)
    result = read(result_file)
    action_files = [evidence / name for name in ("actions.json", "planned-actions.json")]
    saves = []
    assert result["status"] == "COMPLETE" and not result["errors"]
    assert sha(source) == result["sourceSHA256"]
    assert len(actions) == action_count and frame_count(actions) == total_frames
    assert all(actions == read(file) for file in action_files)
    ends = list(accumulate((hold + wait for _, hold, wait in actions), initial=0))
    assert all(a < b for a, b in zip(ends, ends[1:]))
    with frames_file.open(encoding="utf-8") as log:
        observations = [row for line in log if (row := json.loads(line))["type"] == "frame"]
    assert len(observations) == total_frames
    base = spec["indexBase"]
    for i, (start, end) in enumerate(zip(ends, ends[1:])):
        for frame, row in enumerate(observations[start:end], start + 1):
            assert (row["frame"], row["index"]) == (frame, i + base)
    records = result["records"]
    assert len(records) == record_count
    assert len({r["frame"] for r in records}) == len(records)
    assert result["end"] == records[-1]
    assert result["initial"]["frame"] == 0
    initial_save = evidence / "initial.bin"
    assert sha(initial_save) == result["initial"]["stateSHA256"]
    saves.append(initial_save)
    for record in records:
        name, index, frame = (record[key] for key in ("name", "index", "frame"))
        save = evidence / (name + ".bin")
        assert sha(save) == record["stateSHA256"], save
        saves.append(save)
        if name == "initial":
            assert frame == 0 and record == result["initial"]
            continue
        i = index - base
        assert actions[i] == record.get("action", actions[i])
        if name.startswith("frame-"):
            assert base == 1 and ends[i] < frame <= ends[i + 1]
            assert name == f"frame-{frame:06d}"
        else:
            assert frame == ends[i + 1]
        observed = observations[frame - 1]
        for key in ("map", "story", "ticks", "mode", "bank", "dialogue", "player", "camera", "scroll",
                    "entry", "cell", "facing", "script", "banner", "settled", "DAA", "D2AC", "D284", "party", "hp"):
            if key not in observed:
                continue
            assert record[key] == observed[key], (name, key)
    pinned.update([source, actions_file, result_file, frames_file, *action_files, *saves])
    if (start_copy := evidence / "start.bin").is_file():
        assert sha(start_copy) == sha(source)
        pinned.add(start_copy)
    return actions, ends, observations, result


def preview_clips(ends, observations):
    assert all(last < first for (_, _, last, _), (_, first, _, _) in zip(CLIPS, CLIPS[1:]))
    assert CLIPS[-1][2] == len(ends) - 1
    clips = []
    for name, first, last, maps in CLIPS:
        start, end = ends[first - 1], ends[last]
        rows = observations[start:end]
        assert maps <= {row["map"] for row in rows}, name
        assert all(row["mode"] == 0 and row["bank"] not in (0x2b, 0x2c, 0x2d, 0x2e)
                   for row in rows), name
        clips.append(dict(name=name, first=first - 1, last=last - 1, nativeFrames=end - start,
                          startFrame=start, endFrame=end, expectedMaps=sorted(maps)))
    return clips


def perf_routes(old, actions, ends, observations, records, pinned):
    inherited = [{**route, "controls": ["m15"]} for route in old["perf"]]
    assert len(inherited) == 51
    prior = read(M15_PERF)
    assert prior["samples"] == 612 and not prior["nativeMismatches"]
    assert {(row["mode"], row["route"]) for row in prior["comparisons"]} == {
        (mode, route["id"]) for mode in ("legacy", "cold") for route in inherited
    }
    by_name = {row["name"]: row for row in records}
    perf = inherited[:]
    for map_id, name in APPROACHES.items():
        record = by_name[name]
        index, frame = record["index"], record["frame"]
        suffix = ends[index] - frame
        replay = actions[index:]
        if suffix:
            # Mid-action transition saves must already be in the released-key phase.
            assert frame >= ends[index - 1] + actions[index - 1][1]
            replay = [[None, suffix, 0], *replay]
        remaining = FRAMES_PER_SAMPLE
        window = []
        for key, hold, wait in replay:
            hold = min(hold, remaining)
            wait = min(wait, remaining - hold)
            window.append([key, hold, wait])
            remaining -= hold + wait
            if remaining == 0:
                break
        if remaining:
            window.append([None, remaining, 0])
        first_target = next(i for i, row in enumerate(observations[frame:frame + FRAMES_PER_SAMPLE], 1)
                            if row["map"] == map_id)
        perf.append(dict(id=f"region11-{map_id}", target=map_id,
                         source=relative(EVIDENCE / (name + ".bin")), sourceFrame=frame,
                         nextAction=index, releasedFramesBeforeNextAction=suffix, coldFirstTarget=first_target,
                         actions=window, controls=["m15"], allowRow4=True))
    assert len({route["id"] for route in perf}) == len(perf) == 57
    assert all(hold > 0 and wait >= 0 for route in perf for _, hold, wait in route["actions"])
    pinned.update(ROOT / route["source"] for route in perf)
    return perf


def main():
    provenance_path = INTEGRATION / "provenance.json"
    provenance = read(provenance_path)
    official = dict(name="official-region11", source=relative(START), sourceSHA256=START_SHA,
                    actions=relative(ACTIONS), result=relative(EVIDENCE / "result.json"),
                    frames=relative(EVIDENCE / "frames.jsonl"), indexBase=1,
                    contacts={map_id: n - 1 for map_id, n in CONTACTS.items()}, endpoint=ENDPOINT)
    old = read(M15_PLAN)
    region6 = old["region6Regression"]
    region7 = old["region7Regression"]
    region8 = old["region8Regression"]
    region9 = old["region9Regression"]
    region10 = {key: value for key, value in old["official"].items() if key != "contacts"}
    region5 = old["region5Regression"]
    region4 = old["region4Regression"]
    pinned = {M15_PLAN, M15_FREEZE, M15_PERF, M15_HANDOVER, START, WORK / "official-chain/official-region11-replay/end.bin"}

    actions, ends, observations, evidence = validate_replay(official, 1152, 93743, 37, pinned)
    assert (evidence["totalActions"], evidence["totalFrames"]) == (1152, 93743)
    assert sha(START) == sha(M15_HANDOVER) == evidence["sourceSHA256"] == START_SHA
    assert ENDPOINT == {key: evidence["end"][key] for key in ENDPOINT}
    assert sha(ACTIONS) == "ed3ee8589edc03da333e874b5d65ecff015757a343ca07d321fb830bd7579485"
    assert sha(WORK / "official-chain/official-region11-replay/end.bin") == "f7bf8a02451e07f6daa53fbc0d56a83533ba48355ee072c03dfd3763edd272d9"
    native_dir = WORK / "official-chain/official-region11-replay"
    native_result = read(native_dir / "result.json")
    assert native_result["status"] == "COMPLETE"
    assert native_result["actionsSHA256"] == sha(ACTIONS)
    assert native_result["sourceSHA256"] == START_SHA
    assert sha(native_dir / "start.bin") == read(native_dir / "start.json")["sha256"]
    assert sha(native_dir / "end.bin") == native_result["end"]["sha256"]
    assert {key: native_result["end"][key] for key in ENDPOINT} == ENDPOINT
    pinned.update([native_dir / "result.json", native_dir / "start.json", native_dir / "start.bin"])
    for metadata in sorted((WORK / "checkpoints").glob("*.json")):
        checkpoint = metadata.with_suffix(".bin")
        assert sha(checkpoint) == read(metadata)["sha256"], checkpoint
        pinned.update([metadata, checkpoint])
    metadata = WORK / "checkpoints/region11-end-native.json"
    assert sha(metadata) == "f680547262c3d79416932a89ce7ba3b08912d71a6a476c7b8e0489c645b53398"
    assert read(metadata)["sha256"] == sha(native_dir / "end.bin")
    assert all(read(metadata)[k] == v for k,v in ENDPOINT.items())
    assert actions[-1][0] is None and sum(actions[-1][1:]) == 120
    parts = WORK / "official-chain/official-region11-parts.json"
    assert read(parts)["actionsSHA256"] == sha(ACTIONS)
    pinned.add(parts)
    assert observations[0]["story"] == 27 and observations[92184]["story"] == 27 and observations[92185]["story"] == 28
    for map_id,n in CONTACTS.items():
        row = observations[ends[n]-1]
        assert row["map"] == map_id and (row["settled"] or row["script"])
    r10_actions, _, _, r10_evidence = validate_replay(region10,1098,38097,49,pinned)
    assert (r10_evidence["end"]["map"],r10_evidence["end"]["story"],r10_evidence["end"]["currency"]) == ("01-11",27,2818)
    r9_actions, _, _, r9_evidence = validate_replay(region9, 810, 30368, 42, pinned)
    assert sum(row["frame"] > 0 for row in r9_evidence["records"]) == 41
    assert (r9_evidence["end"]["map"], r9_evidence["end"]["story"]) == ("01-23",26)
    assert region9["endpoint"] == {key:r9_evidence["end"][key] for key in region9["endpoint"]}
    r8_actions, _, _, r8_evidence = validate_replay(region8, 625, 21354, 32, pinned)
    assert region8["endpoint"] == {k:r8_evidence["end"][k] for k in region8["endpoint"]}
    assert (r8_evidence["end"]["map"],r8_evidence["end"]["story"]) == ("01-15",25)
    r7_actions, _, _, r7_evidence = validate_replay(region7, 1328, 70186, 43, pinned)
    r6_actions, _, _, r6_evidence = validate_replay(region6, 717, 63131, 42, pinned)
    r5_actions, _, _, r5_evidence = validate_replay(region5, 1669, 55206, 52, pinned)
    r4_actions, _, _, r4_evidence = validate_replay(region4, 262, 14572, 262, pinned)
    assert r4_evidence["end"]["stateSHA256"] == r5_evidence["sourceSHA256"]
    assert endpoint_flags(ROOT / region5["result"].replace("result.json", "end.bin"),
                          r5_evidence["end"]) == region5["endpoint"]
    for key in ("map", "story", "ticks", "mode", "bank", "dialogue", "player", "camera", "scroll"):
        assert evidence["initial"][key] == r10_evidence["end"][key], key

    qa_path = ROOT / old["oldQA"]
    history = read(qa_path)
    pinned.add(qa_path)
    pinned.update(ROOT / route["source"] for route in history)
    qa_totals = dict(routes=len(history) + 8,
                     actions=len(actions) + len(r10_actions) + len(r9_actions) + len(r8_actions) + len(r7_actions) + len(r6_actions) + len(r5_actions) + len(r4_actions) +
                     sum(len(route["actions"]) for route in history),
                     frames=frame_count(actions) + frame_count(r10_actions) + frame_count(r9_actions) + frame_count(r8_actions) + frame_count(r7_actions) + frame_count(r6_actions) + frame_count(r5_actions) + frame_count(r4_actions) +
                     sum(frame_count(route["actions"]) for route in history))
    assert qa_totals == dict(routes=41, actions=8757, frames=470792)
    assert len({official["name"], region10["name"], region9["name"], region8["name"], region7["name"], region6["name"], region5["name"], region4["name"],
                *(route["name"] for route in history)}) == qa_totals["routes"]
    perf = perf_routes(old, actions, ends, observations, evidence["records"], pinned)
    clips = preview_clips(ends, observations)
    assert observations[ends[56]-1]["hp"] == [24,33,36,37,34]
    assert observations[ends[1099]-1]["party"] == ENDPOINT["party"][:-1]
    assert observations[92185]["party"] == ENDPOINT["party"]
    runtime = {}
    m15_hashes = read(M15_FREEZE)
    assert len(m15_hashes) == 1621 and sha(M15_FREEZE) == "3dd7f73a3bb9f687a79d3b5b0ed8c433cdb9b4650e74d1642d7308d361ffc949"
    for name, digest in m15_hashes.items():
        assert sha(ROOT / name) == digest, name
    for base, key in ((M15, "m15RuntimeSHA256"), (WORK, "m16RuntimeSHA256")):
        root = base / "runtime"
        expected = provenance[key]
        assert set(expected) == {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
        for name, digest in expected.items():
            file = root / name
            assert sha(file) == digest, file
            if base == M15:
                assert m15_hashes[relative(file)] == digest, file
            runtime[relative(file)] = digest
    for file in pinned:
        if relative(file) in m15_hashes:
            assert sha(file) == m15_hashes[relative(file)], file
    new_maps = [row["id"] for row in provenance["newMaps"]]
    assert set(new_maps) == set(APPROACHES)
    assert set(CONTACTS) == set(new_maps) | {row["id"] for row in provenance["reusedMaps"]}
    unplated_maps = sorted({row["map"] for row in observations} - CONTACTS.keys())
    pinned.update(ROOT / row["source"] for row in provenance["newMaps"])
    pinned.update(ROOT / row[key] for plate in provenance["newMaps"] for row in plate["pieces"]
                  for key in ("source", "originalCLIMetadata"))
    pinned.update(ROOT / row["source"] for row in provenance["reusedMaps"])
    scope_path = WORK / "region11-scope.json"
    pinned.update(ROOT / row["nativePNG"] for row in read(scope_path)["maps"])
    pinned.update([scope_path, provenance_path, WORK / "art/batch-manifest.json",
                   WORK / "outer-runs/m16-region11-watch-resume.sh"])
    pinned.update(WORK / "scripts" / name for name in (
        "prepare-outer.py", "prepare-art.py", "integrate.py", "outer-common.cjs",
        "coverage-attribution.cjs", "region11-qa.cjs", "region11-perf.cjs",
        "region11-perf-summary.py", "region11-preview.cjs", "region11-contact.py", "run-region11-outer.sh"))
    publish("outer-plan.json", dict(official=official, region10Regression=region10, region9Regression=region9, region8Regression=region8, region7Regression=region7, region6Regression=region6, region5Regression=region5,
                                   region4Regression=region4, newMaps=new_maps,
                                   unplatedOfficialMaps=unplated_maps, oldQA=relative(qa_path),
                                   qaTotals=qa_totals, perf=perf, savedM15=relative(M15_PERF), clips=clips))
    pinned.add(INTEGRATION / "outer-plan.json")
    publish("outer-freeze.json", {**m15_hashes, **runtime, **{relative(p): sha(p) for p in sorted(pinned)}})
    print("Verified 1152 official actions, 93743 frames, 37 records and the story-28 endpoint.")
    print(f"Frozen {len(runtime)} runtime files and {len(pinned)} inputs for 41 QA routes and 57 perf routes.")


if __name__ == "__main__":
    main()
