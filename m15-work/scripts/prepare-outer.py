"""Validate the accepted replays, then freeze the M15 supervisor run inputs."""

import hashlib
import json
import subprocess
from itertools import accumulate
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "m15-work"
M14 = ROOT / "m14-work"
INTEGRATION = WORK / "integration"
EVIDENCE = WORK / "play/official-region10"
START = M14 / "official-chain/official-region9-replay/end.bin"
START_SHA = "39440ffa00aab883c779c546b839b4a33256225e8fc76645ea33d6945a6870a7"
ACTIONS = WORK / "official-chain/official-region10-actions.json"
M14_PLAN = M14 / "integration/outer-plan.json"
M14_FREEZE = M14 / "integration/outer-freeze.json"
M14_PERF = M14 / "results/m14-region9-20261127T131228458918606Z/perf/comparison.json"
M14_HANDOVER = M14 / "official-chain/official-region9-replay/end.bin"
FRAMES_PER_SAMPLE = 1792

# Action numbers in the accepted one-based browser log.
CONTACTS = dict(zip(("01-23","01-1f","01-1e","01-04","01-03","01-08","01-0e","01-06","01-07","01-10","01-11","01-12","01-15","01-14","01-16"),
                    (0,30,50,100,200,250,300,400,500,880,1098,928,950,1016,1045)))
CLIPS = [("Merchant exchanges 0b for 0c",5,8,{"01-23"}), ("Recover jade 08",490,496,{"01-07"}),
         ("Jade witness",947,951,{"01-15"}), ("Merchant witness",973,977,{"01-15"}),
         ("Pay 500 for the hearing",1023,1029,{"01-14"}), ("Story 27 after the hearing",1057,1060,{"01-12"}),
         ("Settled capital doorway",1093,1098,{"01-11"})]
APPROACHES = {"01-0e":"action-0250", "01-06":"action-0389", "01-07":"action-0433", "01-14":"action-1000"}
ENDPOINT = dict(frame=38097,map="01-11",entry=7,cell=[6,9],story=27,bank=4,mode=0,
                currency=2818,dialogue=0,facing=1,script=0,banner=0,settled=True,
                DAA=["e6","52","be","33"], D2AC=["10","01"], D284=["06","01","07","01"],
                party=["02","17","24","6a","03"], hp=[0,0,4,27,34])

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


def supplemental_record(name, observations):
    # Only these checkpoint bytes were verified in the route preflight.
    frame, digest, map_id, cell, facing = {
        "action-0389": (12254, "fa0db8dc55bdbcdeaed2cd71dd46afd08624de489d461069569007f21db7004f",
                        "01-0e", [13, 33], 3),
        "action-0433": (13526, "e1da23b00eea37f365215dc4e6584de7f92d2358c5206b87015ae496751309c7",
                        "01-06", [16, 14], 0),
    }[name]
    save = EVIDENCE / (name + ".bin")
    if sha(save) != digest:
        raise ValueError(f"{save}: checkpoint SHA-256 mismatch")
    row, = (r for r in observations if r["frame"] == frame)
    if name != f"action-{row['index']:04d}":
        raise ValueError(f"{name}: replay index {row['index']} at frame {frame}")
    inspect = """
        const {core, fieldDetails} = require('./m15-work/scripts/native-play.cjs');
        core().then(c => {
            c.state(require('fs').readFileSync(process.argv[1]));
            const meta = c.meta();
            console.log(JSON.stringify({...meta, ...fieldDetails(c.read, meta)}));
        }).catch(error => { console.error(error); process.exitCode = 1; });
    """
    output = subprocess.check_output(["node", "-e", inspect, save], cwd=ROOT)
    state = json.loads(output.splitlines()[-1])  # The core prints its ROM header before the JSON.
    expected = dict(map=map_id, cell=cell, facing=facing, bank=5, entry=0, mode=0,
                    dialogue=0, script=0, banner=0, settled=True, story=26,
                    party=["02", "17", "24", "6a", "03"], hp=[0, 0, 4, 27, 34],
                    DAA=["e6", "52", "be", "33"], D284=["06", "01", "07", "01"], D2AC=["10", "01"])
    for key, value in expected.items():
        if not state[key] == row[key] == value:
            raise ValueError(f"{name} {key}: checkpoint={state[key]}, replay={row[key]}, expected={value}")
    return row


def perf_routes(old, actions, ends, observations, records, pinned):
    inherited = [{**route, "controls": ["m14"]} for route in old["perf"]]
    assert len(inherited) == 47
    prior = read(M14_PERF)
    assert prior["samples"] == 564 and not prior["nativeMismatches"]
    assert {(row["mode"], row["route"]) for row in prior["comparisons"]} == {
        (mode, route["id"]) for mode in ("legacy", "cold") for route in inherited
    }
    by_name = {row["name"]: row for row in records}
    perf = inherited[:]
    for map_id, name in APPROACHES.items():
        record = by_name[name] if name in by_name else supplemental_record(name, observations)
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
        perf.append(dict(id=f"region10-{map_id}", target=map_id,
                         source=relative(EVIDENCE / (name + ".bin")), sourceFrame=frame,
                         nextAction=index, releasedFramesBeforeNextAction=suffix, coldFirstTarget=first_target,
                         actions=window, controls=["m14"], allowRow4=True))
    assert len({route["id"] for route in perf}) == len(perf) == 51
    assert all(hold > 0 and wait >= 0 for route in perf for _, hold, wait in route["actions"])
    pinned.update(ROOT / route["source"] for route in perf)
    return perf


def main():
    provenance_path = INTEGRATION / "provenance.json"
    provenance = read(provenance_path)
    official = dict(name="official-region10", source=relative(START), sourceSHA256=START_SHA,
                    actions=relative(ACTIONS), result=relative(EVIDENCE / "result.json"),
                    frames=relative(EVIDENCE / "frames.jsonl"), indexBase=1,
                    contacts={map_id: n - 1 for map_id, n in CONTACTS.items()}, endpoint=ENDPOINT)
    old = read(M14_PLAN)
    region6 = old["region6Regression"]
    region7 = old["region7Regression"]
    region8 = old["region8Regression"]
    region9 = {key: value for key, value in old["official"].items() if key != "contacts"}
    region5 = old["region5Regression"]
    region4 = old["region4Regression"]
    pinned = {M14_PLAN, M14_FREEZE, M14_PERF, M14_HANDOVER, START, WORK / "official-chain/official-region10-replay/end.bin"}

    actions, ends, observations, evidence = validate_replay(official, 1098, 38097, 49, pinned)
    assert (evidence["totalActions"], evidence["totalFrames"]) == (1098, 38097)
    assert sha(START) == sha(M14_HANDOVER) == evidence["sourceSHA256"] == START_SHA
    assert ENDPOINT == {key: evidence["end"][key] for key in ENDPOINT}
    assert sha(ACTIONS) == "2d719d8873e1510898f61986966767e6edeca11446bb46789b837163abb1a490"
    assert sha(WORK / "official-chain/official-region10-replay/end.bin") == "c92bae8c3a6b26eac8af022c21ecb8fad90a6265c07050c9e432e6ef2d50646d"
    native_dir = WORK / "official-chain/official-region10-replay"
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
    assert observations[0]["story"] == 26 and observations[36830]["story"] == 27
    for map_id, n in CONTACTS.items():
        row = observations[ends[n] - 1] if n else evidence["initial"]
        assert row["map"] == map_id and (row["settled"] or (map_id == "01-16" and row["script"])), (map_id, n)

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
        assert evidence["initial"][key] == r9_evidence["end"][key], key

    qa_path = ROOT / old["oldQA"]
    history = read(qa_path)
    pinned.add(qa_path)
    pinned.update(ROOT / route["source"] for route in history)
    qa_totals = dict(routes=len(history) + 7,
                     actions=len(actions) + len(r9_actions) + len(r8_actions) + len(r7_actions) + len(r6_actions) + len(r5_actions) + len(r4_actions) +
                     sum(len(route["actions"]) for route in history),
                     frames=frame_count(actions) + frame_count(r9_actions) + frame_count(r8_actions) + frame_count(r7_actions) + frame_count(r6_actions) + frame_count(r5_actions) + frame_count(r4_actions) +
                     sum(frame_count(route["actions"]) for route in history))
    assert qa_totals == dict(routes=40, actions=7605, frames=377049)
    assert len({official["name"], region9["name"], region8["name"], region7["name"], region6["name"], region5["name"], region4["name"],
                *(route["name"] for route in history)}) == qa_totals["routes"]
    perf = perf_routes(old, actions, ends, observations, evidence["records"], pinned)
    clips = preview_clips(ends, observations)
    checkpoints = [(765, "pocket2", ["06","01","07","01","0c","01","00","00"]),
                   (15402, "pocket2", ["06","01","07","01","0c","01","08","01"]),
                   (29470, "questFlags", ["0c","f6","00"]), (30808, "questFlags", ["0c","f7","00"]),
                   (32667, "currency", 2818), (36831, "story", 27), (38097, "settled", True)]
    for clip, (frame, field, expected) in zip(clips, checkpoints, strict=True):
        assert clip["startFrame"] < frame <= clip["endFrame"] and observations[frame-1][field] == expected
    assert observations[32665]["currency"] == 3318

    runtime = {}
    m14_hashes = read(M14_FREEZE)
    assert len(m14_hashes) == 1361 and sha(M14_FREEZE) == "f2f4e20b2e82e988218137aa2830ed087a44645fb74f115cf87e98593de11f1e"
    for name, digest in m14_hashes.items():
        assert sha(ROOT / name) == digest, name
    for base, key in ((M14, "m14RuntimeSHA256"), (WORK, "m15RuntimeSHA256")):
        root = base / "runtime"
        expected = provenance[key]
        assert set(expected) == {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
        for name, digest in expected.items():
            file = root / name
            assert sha(file) == digest, file
            if base == M14:
                assert m14_hashes[relative(file)] == digest, file
            runtime[relative(file)] = digest
    for file in pinned:
        if relative(file) in m14_hashes:
            assert sha(file) == m14_hashes[relative(file)], file
    new_maps = [row["id"] for row in provenance["newMaps"]]
    assert set(new_maps) == set(APPROACHES)
    assert set(CONTACTS) == set(new_maps) | {row["id"] for row in provenance["reusedMaps"]}
    unplated_maps = sorted({row["map"] for row in observations} - CONTACTS.keys())
    pinned.update(ROOT / row["source"] for row in provenance["newMaps"])
    pinned.update(ROOT / row[key] for plate in provenance["newMaps"] for row in plate["pieces"]
                  for key in ("source", "originalCLIMetadata"))
    pinned.update(ROOT / row["source"] for row in provenance["reusedMaps"])
    scope_path = WORK / "region10-scope.json"
    pinned.update(ROOT / row["nativePNG"] for row in read(scope_path)["maps"])
    pinned.update([scope_path, provenance_path, WORK / "art/batch-manifest.json",
                   WORK / "outer-runs/m15-region10-watch-resume.sh"])
    pinned.update(WORK / "scripts" / name for name in (
        "prepare-outer.py", "prepare-art.py", "integrate.py", "outer-common.cjs",
        "coverage-attribution.cjs", "region10-qa.cjs", "region10-perf.cjs",
        "region10-perf-summary.py", "region10-preview.cjs", "region10-contact.py", "run-region10-outer.sh"))
    publish("outer-plan.json", dict(official=official, region9Regression=region9, region8Regression=region8, region7Regression=region7, region6Regression=region6, region5Regression=region5,
                                   region4Regression=region4, newMaps=new_maps,
                                   unplatedOfficialMaps=unplated_maps, oldQA=relative(qa_path),
                                   qaTotals=qa_totals, perf=perf, savedM14=relative(M14_PERF), clips=clips))
    pinned.add(INTEGRATION / "outer-plan.json")
    publish("outer-freeze.json", {**m14_hashes, **runtime, **{relative(p): sha(p) for p in sorted(pinned)}})
    print("Verified 1098 official actions, 38097 frames, 49 records and the story-27 endpoint.")
    print(f"Frozen {len(runtime)} runtime files and {len(pinned)} inputs for 40 QA routes and 51 perf routes.")


if __name__ == "__main__":
    main()
