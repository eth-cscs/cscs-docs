"""Tests of the probes against a saved system, so that they run without access
to a cluster:

    python3 -m unittest discover -s probes/tests
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))

import probes  # noqa: E402
import views  # noqa: E402
from system import ProbeError, System  # noqa: E402

ALPHA = os.path.join(HERE, "fixtures", "alpha")


def build(name, source, publish=False):
    return probes.PROBES[name].build(System(ALPHA), source, publish)


def qos_entry(name, **limits):
    """A QoS as slurm.load_qos returns it, with no limits but those given."""
    entry = {"name": name, "grp_nodes": None, "job_nodes": None, "user_nodes": None,
             "user_jobs": None, "user_submit": None, "account_jobs": None, "account_submit": None,
             "job_node_minutes": None, "maxwall": None, "priority": 0, "preempt": [],
             "deny_on_limit": False}
    entry.update(limits)
    return entry


def by_name(items, key="name"):
    return dict((item[key], item) for item in items)


class Partitions(unittest.TestCase):
    def setUp(self):
        self.model = build("partitions", "intended")
        self.partitions = by_name(self.model["partitions"])

    def test_nodes_limited_by_partition_qos(self):
        nodes = self.partitions["normal"]["nodes"]
        self.assertEqual((nodes["pool"], nodes["usable"]), (16, 12))
        self.assertEqual(nodes["limited_by"], {"source": "partition QoS", "qos": ["normalp"],
                                               "limit": "GrpTRES node=12"})

    def test_nodes_limited_by_allowed_qos(self):
        # `stop` lets no job run, so `big` is the only QoS a job can use.
        nodes = self.partitions["big"]["nodes"]
        self.assertEqual(nodes["usable"], 6)
        self.assertEqual(nodes["limited_by"]["source"], "allowed QoS")
        self.assertEqual(nodes["limited_by"]["qos"], ["big"])

    def test_nodes_without_qos_limit(self):
        self.assertEqual(self.partitions["xfer"]["nodes"],
                         {"pool": 2, "usable": 2, "limited_by": None})

    def test_job_nodes_take_the_tighter_limit(self):
        job_nodes = self.partitions["debug"]["job_nodes"]
        self.assertEqual(job_nodes["max"], 2)
        self.assertEqual(job_nodes["limited_by"]["limit"], "MaxTRES node=2")
        self.assertEqual(self.partitions["xfer"]["job_nodes"],
                         {"max": 1, "limited_by": {"source": "partition", "limit": "MaxNodes=1"},
                          "size_max": 1})

    def test_job_nodes_include_qos_group_limits(self):
        # One job cannot hold more nodes than all the jobs of its QoS together.
        # size_max leaves the group limits out: it is what the table shows per job.
        self.assertEqual(self.partitions["normal"]["job_nodes"],
                         {"max": 12, "limited_by": {"source": "partition QoS", "qos": ["normalp"],
                                                    "limit": "GrpTRES node=12"},
                          "size_max": None})
        self.assertEqual(self.partitions["big"]["job_nodes"],
                         {"max": 6, "limited_by": {"source": "allowed QoS", "qos": ["big"],
                                                   "limit": "GrpTRES node=6"},
                          "size_max": None})
        self.assertEqual(self.partitions["debug"]["job_nodes"]["size_max"], 2)

    def test_job_nodes_of_several_allowed_qos_take_the_largest(self):
        # A job runs under one QoS, so the limits of the allowed QoS are not added.
        qos = {"a": qos_entry("a", grp_nodes=6), "b": qos_entry("b", job_nodes=4),
               "c": qos_entry("c"), "stop": qos_entry("stop", user_jobs=0)}
        partition = {"maxnodes": "UNLIMITED", "qos": None, "allowqos": ["a", "b", "stop"]}
        self.assertEqual(probes.job_nodes(partition, qos),
                         (6, {"source": "allowed QoS", "qos": ["a", "b"],
                              "limit": "GrpTRES node=6, MaxTRES node=4"}))
        partition["allowqos"] = ["a", "c"]
        self.assertEqual(probes.job_nodes(partition, qos), (None, None))

    def test_job_node_minutes(self):
        self.assertEqual(self.partitions["debug"]["job_node_minutes"],
                         {"max": 60, "limited_by": {"source": "partition QoS", "qos": ["debug-qos"],
                                                    "limit": "MaxTRESMins node=60"}})
        self.assertEqual(self.partitions["normal"]["job_node_minutes"], {"max": None, "limited_by": None})
        self.assertEqual(self.model["qos"]["debug-qos"]["max_node_minutes_per_job"], 60)

    def test_deny_on_limit(self):
        self.assertTrue(self.model["qos"]["debug-qos"]["deny_on_limit"])
        self.assertFalse(self.model["qos"]["normalp"]["deny_on_limit"])

    def test_times_are_normalised(self):
        self.assertEqual(self.partitions["debug"]["time"], {"default": "00:30:00", "max": "00:30:00"})
        self.assertEqual(self.partitions["big"]["time"]["max"], "2-00:00:00")
        self.assertEqual(self.partitions["xfer"]["time"]["max"], "1-00:00:00")

    def test_qos_that_no_partition_names_is_left_out(self):
        self.assertEqual(sorted(self.model["qos"]), ["big", "debug-qos", "normal", "normalp", "stop"])
        self.assertTrue(self.model["qos"]["stop"]["blocks_jobs"])
        self.assertEqual(self.model["qos"]["big"]["preempts"], ["normal"])

    def test_fields_for_agents_are_not_table_columns(self):
        self.assertEqual(self.partitions["normal"]["allowed_qos"], ["normal", "stop"])
        self.assertEqual(self.partitions["big"]["priority_tier"], 30)
        self.assertIsNone(self.partitions["xfer"]["allowed_qos"])
        headers = [title for title, _ in probes.PARTITIONS.columns]
        self.assertEqual(headers, ["Partition", "Nodes", "Max nodes in use", "Max nodes/job",
                                   "Default time", "Max time"])

    def test_nodes_in_use_column_only_where_a_qos_group_limit_is_set(self):
        rows = probes.PARTITIONS.rows(self.model)
        self.assertIn("Max nodes in use", [t for t, _ in probes.PARTITIONS.table_columns(rows)])
        # A cluster where no QoS limits the nodes of a partition, such as most of them.
        for row in rows:
            row["nodes"]["limited_by"] = None
        self.assertNotIn("Max nodes in use", [t for t, _ in probes.PARTITIONS.table_columns(rows)])

    def test_published_model_has_no_accounts_or_hidden_partitions(self):
        self.assertEqual(self.partitions["big"]["allowed_accounts"], ["proj1"])
        self.assertIn("staff", self.partitions)
        published = by_name(build("partitions", "intended", publish=True)["partitions"])
        self.assertNotIn("staff", published)
        for partition in published.values():
            self.assertNotIn("allowed_accounts", partition)
            self.assertNotIn("allowed_groups", partition)

    def test_last_default_partition_is_the_default(self):
        # slurmctld uses the last of several partitions that set Default=YES.
        import tempfile
        import slurm
        with tempfile.NamedTemporaryFile("w", suffix=".conf") as conf:
            conf.write("NodeName=nid001 CoresPerSocket=64\n"
                       "PartitionName=a Default=YES Nodes=nid001\n"
                       "PartitionName=b Default=YES Nodes=nid001\n")
            conf.flush()
            self.assertEqual([(p["name"], p["default"]) for p in slurm.load_conf(conf.name)],
                             [("a", False), ("b", True)])

    def test_live_reports_the_running_system(self):
        live = by_name(build("partitions", "live")["partitions"])
        self.assertEqual(self.partitions["normal"]["time"]["max"], "1-00:00:00")
        self.assertEqual(live["normal"]["time"]["max"], "06:00:00")
        self.assertEqual(live["normal"]["nodes"]["usable"], 12)

    def test_markdown(self):
        data = views.envelope("alpha", "intended", "00000000",
                              {"partitions": build("partitions", "intended", publish=True)})
        self.assertEqual(views.to_markdown(data), "\n".join([
            "<!-- Generated by probes/probe.sh from: `slurm.conf` and `sacctmgr show qos`",
            "     Do not edit. Regenerate by running probes/probe.sh --generate on alpha. -->",
            "",
            "| Partition | Nodes | Max nodes in use | Max nodes/job | Default time | Max time |",
            "|---|---|---|---|---|---|",
            "| `normal` (default) | 16 | 12 | unlimited | 01:00:00 | 1-00:00:00 |",
            "| `big` | 16 | 6 | unlimited | 01:00:00 | 2-00:00:00 |",
            "| `debug` | 16 | - | 2 | 00:30:00 | 00:30:00 (60 node-minutes/job) |",
            "| `xfer` | 2 | - | 1 | 01:00:00 | 1-00:00:00 |",
            "",
        ]))

    def test_table_order_of_partitions(self):
        # normal first, then from most nodes to fewest and by name, then debug and xfer.
        names = [("xfer", 2), ("low", 100), ("debug", 200), ("big", 100), ("normal", 50), ("tiny", 4)]
        self.assertEqual([n for n, _ in sorted(names, key=lambda p: probes.partition_order(*p))],
                         ["normal", "big", "low", "tiny", "debug", "xfer"])
        # The JSON keeps the partitions sorted by name.
        self.assertEqual([p["name"] for p in self.model["partitions"]],
                         ["big", "debug", "normal", "staff", "xfer"])

    def test_json_round_trip_renders_the_same_table(self):
        data = views.envelope("alpha", "intended", "00000000",
                              {"partitions": build("partitions", "intended", publish=True)})
        self.assertEqual(views.to_markdown(views.from_json(views.to_json(data))),
                         views.to_markdown(data))


class NodeTypes(unittest.TestCase):
    def test_intended(self):
        nodetypes = [n for n in build("nodetypes", "intended")["nodetypes"] if n["partition"] == "normal"]
        self.assertEqual([(n["nodes"], n["cpus"], n["memory_gb"], n["gres"], n["features"])
                          for n in nodetypes],
                         [(10, 288, 781, "gpu:4", ["fast", "gpu", "thp_always", "thp_never"]),
                          (6, 288, 781, "gpu:4", ["gpu", "thp_always"])])

    def test_node_type_and_feature_sets(self):
        nodetypes = build("nodetypes", "intended")["nodetypes"]
        self.assertEqual([(n["partition"], n["type"], n["installed_memory_gb"], n["feature_sets"])
                          for n in nodetypes if n["partition"] in ("normal", "xfer")],
                         [("normal", "gh200", None, ["thp"]), ("normal", "gh200", None, ["thp"]),
                          ("xfer", "zen2", 256, [])])

    def test_feature_sets(self):
        self.assertEqual(probes.feature_sets(["gh", "gpu", "thp_never", "nvidia_vboost_enabled"]),
                         ["vboost", "thp"])
        self.assertEqual(probes.feature_sets(["amdgpu_spx", "amdgpu_tpx", "amdgpu_cpx"]), ["amdgpu"])
        self.assertEqual(probes.feature_sets(["AMD_EPYC_7742", "mc", "startx"]), [])

    def test_markdown_counts_together_what_it_does_not_distinguish(self):
        data = views.envelope("alpha", "intended", "00000000",
                              {"nodetypes": build("nodetypes", "intended", True)})
        self.assertEqual(views.to_markdown(data).split("\n")[3:], [
            "| Partition | Nodes | Node type | Features |",
            "|---|---|---|---|",
            "| `normal` | 16 | [gh200][ref-alps-gh200-node] | [thp][ref-slurm-features-thp] |",
            "| `big` | 16 | [gh200][ref-alps-gh200-node] | [thp][ref-slurm-features-thp] |",
            "| `debug` | 16 | [gh200][ref-alps-gh200-node] | [thp][ref-slurm-features-thp] |",
            "| `xfer` | 2 | [zen2 256 GB][ref-alps-zen2-node] | none |",
            "",
        ])

    def test_hidden_partitions_are_left_out(self):
        names = set(n["partition"] for n in build("nodetypes", "intended")["nodetypes"])
        self.assertEqual(names, {"big", "debug", "normal", "xfer"})

    def test_live_matches_intended(self):
        def normal_and_xfer(source):
            return [n for n in build("nodetypes", source)["nodetypes"]
                    if n["partition"] in ("normal", "xfer")]
        self.assertEqual(normal_and_xfer("live"), normal_and_xfer("intended"))


class Nodes(unittest.TestCase):
    def test_every_node_counted_by_type_and_memory(self):
        # The zen2 nodes are not all in a published partition, and are counted.
        # The data transfer nodes come last.
        self.assertEqual([(n["type"], n["installed_memory_gb"], n["data_transfer"], n["nodes"],
                           n["sockets"], n["gpus"]) for n in build("nodes", "intended")["nodes"]],
                         [("gh200", None, False, 16, 64, 64), ("zen2", 512, False, 4, 8, 0),
                          ("zen2", 256, True, 2, 4, 0)])

    def test_node_configured_with_less_memory_keeps_its_configuration(self):
        large = build("nodes", "intended")["nodes"][1]
        self.assertEqual(large["memory_gb"], [444, 474])

    def test_data_transfer_node_is_only_in_a_data_transfer_partition(self):
        hidden = {"staff"}
        def transfer(*partitions):
            return probes.data_transfer_node({"partitions": list(partitions)}, hidden)
        self.assertTrue(transfer("xfer"))
        self.assertTrue(transfer("xfer", "staff"))        # hidden partitions do not count
        self.assertFalse(transfer("xfer", "normal"))      # a node that can also run jobs
        self.assertFalse(transfer("normal"))
        self.assertFalse(transfer("staff"))               # in no visible partition
        self.assertFalse(transfer())

    def test_sockets_are_those_of_the_hardware(self):
        # Slurm can give a node fewer sockets than it has: the node is still
        # recognised, and the configured value is reported.
        node = {"name": "nid000001", "sockets": 1, "cores_per_socket": 64, "memory_mib": 514901, "gres": ""}
        self.assertEqual(probes.node_type(node)[0], "zen2")
        self.assertEqual(probes.memory_configuration(node, "zen2", [256, 512]), 512)

    def test_unknown_node_type_is_an_error(self):
        node = {"name": "nid000001", "sockets": 2, "cores_per_socket": 16, "memory_mib": 1000, "gres": ""}
        with self.assertRaises(ProbeError):
            probes.node_type(node)

    def test_memory_above_every_configuration_is_an_error(self):
        node = {"name": "nid000001", "sockets": 2, "cores_per_socket": 64, "memory_mib": 600000, "gres": ""}
        with self.assertRaises(ProbeError):
            probes.memory_configuration(node, "zen2", [256, 512])

    def test_live_matches_intended(self):
        self.assertEqual(build("nodes", "live"), build("nodes", "intended"))

    def test_markdown(self):
        data = views.envelope("alpha", "intended", "00000000", {"nodes": build("nodes", "intended", True)})
        self.assertEqual(views.to_markdown(data).split("\n")[3:], [
            "| Node type | Memory | Nodes | CPU sockets | GPUs |",
            "|---|---|---|---|---|",
            "| [gh200][ref-alps-gh200-node] | -- | 16 | 64 | 64 |",
            "| [zen2][ref-alps-zen2-node] | 512 GB | 4 | 8 | none |",
            "",
            "In addition, two [zen2][ref-alps-zen2-node] nodes are reserved for data transfer in the "
            "`xfer` partition, and cannot run compute jobs.",
            "",
        ])

    def test_counts_in_prose_are_words_up_to_nine(self):
        self.assertEqual([probes.in_words(n) for n in (0, 1, 2, 9, 10, 946)],
                         ["zero", "one", "two", "nine", "10", "946"])

    def test_no_note_without_data_transfer_nodes(self):
        model = build("nodes", "intended", True)
        model["nodes"] = [entry for entry in model["nodes"] if not entry["data_transfer"]]
        data = views.envelope("alpha", "intended", "00000000", {"nodes": model})
        self.assertNotIn("data transfer", views.to_markdown(data))


class Filesystems(unittest.TestCase):
    def test_variables_that_share_a_path_share_an_entry(self):
        model = build("filesystems", "intended", publish=True)
        self.assertEqual([f["variables"] for f in model["filesystems"]],
                         [["HOME"], ["SCRATCH"], ["STORE", "PROJECT"]])

    def test_published_paths_do_not_identify_the_user(self):
        published = build("filesystems", "intended", publish=True)["filesystems"]
        self.assertEqual([f["path_template"] for f in published],
                         ["/users/$USER", "/capstor/scratch/cscs/$USER",
                          "/capstor/store/cscs/<customer>/<group_id>"])
        self.assertNotIn("alice", views.to_json(published))
        self.assertNotIn("proj0", views.to_json(published))
        self.assertEqual(build("filesystems", "live")["filesystems"][0]["path"], "/users/alice")

    def test_storage(self):
        model = build("filesystems", "intended")
        self.assertEqual([(f["filesystem"], f["storage"]) for f in model["filesystems"]],
                         [("home", "vadret"), ("scratch", "capstor"), ("store", "capstor")])


class Versions(unittest.TestCase):
    def test_versions(self):
        tools = by_name(build("versions", "intended")["tools"], key="id")
        self.assertEqual(tools["slurm"]["version"], "25.05.1")
        self.assertEqual(tools["os"]["version"], "SUSE Linux Enterprise Server 15 SP6")
        self.assertIsNone(tools["podman"]["version"])
        row = [r for r in probes.VERSIONS.rows({"tools": list(tools.values())}) if r["id"] == "podman"][0]
        self.assertEqual(probes.VERSIONS.columns[1][1](row), "`not available`")


class Usage(unittest.TestCase):
    def test_usage(self):
        model = build("usage", "live")
        normal = by_name(model["partitions"])["normal"]
        self.assertEqual(normal["nodes"], {"total": 16, "idle": 3,
                                           "by_state": {"allocated": 11, "drained": 2, "idle": 3}})
        self.assertEqual(normal["qos_nodes"], {"qos": "normalp", "limit": 12, "in_use": 11, "free": 1})
        self.assertEqual(normal["jobs"]["running"], 2)
        self.assertEqual(list(normal["jobs"]["pending_reasons"].items()),
                         [("QOSGrpNodeLimit", 2), ("InvalidQOS", 1), ("MaxJobsPerAccount", 1), ("Priority", 1)])
        self.assertEqual(list(model["qos"]), ["normalp"])


    def test_who_holds_the_nodes(self):
        normal = by_name(build("usage", "live")["partitions"])["normal"]
        self.assertEqual(normal["running"]["nodes"], 11)
        # One user holds 8 of the 11 nodes; the user is not named.
        self.assertEqual(normal["running"]["largest_user_nodes"], 8)
        self.assertEqual(normal["running"]["by_account"][0], {"account": "proj1", "nodes": 8, "jobs": 1})
        # Three jobs are ready and wait for nodes; a job array is one job.
        self.assertEqual((normal["waiting"]["jobs"], normal["waiting"]["nodes"]), (3, 7))


def build_with(name, **options):
    system = System(ALPHA)
    system.options = options
    return probes.PROBES[name].build(system, "live", False)


class Jobs(unittest.TestCase):
    def test_default_is_the_pending_jobs_of_the_user(self):
        model = build_with("jobs")
        self.assertEqual([job["id"] for job in model["jobs"]], ["105"])

    def test_priority_weights_in_days_of_waiting(self):
        priority = build_with("jobs")["priority"]
        self.assertEqual(priority["weights"]["fairshare"], 2000)
        self.assertEqual(priority["age_points_per_day"], 100)
        # 0.1 of fair share is 200 points, which a job gains in 2 days.
        self.assertEqual(priority["days_of_waiting_per_fairshare_tenth"], 2.0)
        self.assertIsNone(priority["usage_half_life_days"])
        self.assertEqual(priority["usage_reset"], "monthly")

    def test_pending_job(self):
        job = build_with("jobs", jobs=["105"])["jobs"][0]
        self.assertEqual((job["state"], job["reason"]), ("PENDING", "Priority"))
        self.assertIn("higher priority", job["reason_means"])
        self.assertEqual(job["waited_hours"], 12.0)
        # One entry for each partition that the job was submitted to.
        normal, debug = job["queue"]
        self.assertEqual(normal["priority"]["total"], 1190)
        self.assertEqual(normal["priority"]["fairshare_factor"], 0.02)
        self.assertEqual(normal["ahead"], {"jobs": 2, "nodes": 5,
                                           "same_account": {"jobs": 0, "nodes": 0},
                                           "by_account": [{"account": "proj1", "nodes": 5, "jobs": 2}]})
        self.assertEqual((debug["partition"], debug["ahead"]["jobs"]), ("debug", 0))

    def test_array_is_found_by_the_id_of_the_array(self):
        model = build_with("jobs", jobs=["104"])
        self.assertEqual([job["id"] for job in model["jobs"]], ["104_[0-3]"])
        # Only job 103 has a higher priority. It is of the same project, and
        # its owner has taken 20 points off it with nice.
        ahead = model["jobs"][0]["queue"][0]["ahead"]
        self.assertEqual((ahead["jobs"], ahead["same_account"]), (1, {"jobs": 1, "nodes": 4}))
        self.assertEqual(build_with("jobs", jobs=["103"])["jobs"][0]["queue"][0]["priority"]["nice"], 20)

    def test_job_that_left_the_queue_is_read_from_accounting(self):
        model = build_with("jobs", jobs=["90", "999"])
        jobs = by_name(model["jobs"], "id")
        self.assertEqual(sorted(jobs), ["90_0", "90_1"])
        self.assertEqual((jobs["90_0"]["state"], jobs["90_0"]["waited_hours"]), ("COMPLETED", 54.0))
        self.assertEqual((jobs["90_0"]["last_reason"], jobs["90_0"]["time_limit"]),
                         ("QOSGrpNodeLimit", "12:00:00"))
        self.assertFalse(build_with("jobs", jobs=["103"])["jobs"][0]["mine"])
        # Cancelled after a day without starting.
        self.assertEqual((jobs["90_1"]["state"], jobs["90_1"]["started"], jobs["90_1"]["waited_hours"]),
                         ("CANCELLED", None, 24.0))
        self.assertEqual(model["not_found"], ["999"])

    def test_job_of_a_stopped_project(self):
        # proj4 was stopped after job 108 was submitted: the job still has the
        # QoS normal, and a reason that does not say that it will never start.
        job = build_with("jobs", jobs=["108"])["jobs"][0]
        self.assertEqual((job["qos"], job["reason"], job["account_qos"]), ("normal", "InvalidQOS", ["stop"]))
        self.assertTrue(job["project_stopped"])
        self.assertIn("project of the job is stopped", job["reason_means"])
        self.assertEqual(job["account_partitions"], [])
        self.assertIsNone(job["queue"][0]["ahead"])

    def test_job_with_a_qos_that_its_account_no_longer_has(self):
        # proj3 runs jobs again, and job 107 still has the QoS that stopped it.
        job = build_with("jobs", jobs=["107"])["jobs"][0]
        self.assertEqual((job["qos"], job["reason"]), ("stop", "MaxJobsPerAccount"))
        self.assertFalse(job["project_stopped"])
        self.assertEqual(job["account_qos"], ["normal"])
        self.assertIn("no longer has", job["reason_means"])
        # `big` takes only the QoS big and stop, and only the account proj1.
        self.assertEqual(job["account_partitions"], ["debug", "normal", "staff", "xfer"])

    def test_job_of_a_project_that_runs(self):
        job = build_with("jobs", jobs=["105"])["jobs"][0]
        self.assertEqual((job["project_stopped"], job["account_qos"]), (False, ["normal"]))
        self.assertIn("higher priority", job["reason_means"])

    def test_reasons(self):
        self.assertIn("will not start", probes.reason_means("InvalidQOS"))
        self.assertIn("limit", probes.reason_means("QOSGrpCpuLimit"))
        self.assertIsNone(probes.reason_means("SomethingNew"))


class FairShare(unittest.TestCase):
    def test_default_is_the_accounts_of_the_user(self):
        model = build_with("fairshare")
        self.assertEqual([a["account"] for a in model["accounts"]], ["proj2", "proj3"])

    def test_account_ahead_of_its_share(self):
        model = build_with("fairshare", accounts=["proj1", "proj2", "nope"])
        accounts = by_name(model["accounts"], "account")
        # proj2 is alone under p-proj2, which is what is compared with the others.
        proj2 = accounts["proj2"]
        self.assertEqual(proj2["compared_as"], "p-proj2")
        self.assertEqual([entry["name"] for entry in proj2["path"]], ["p-proj2", "proj2"])
        self.assertEqual((proj2["share"], proj2["usage"], proj2["usage_to_share"]), (0.1, 0.7, 7.0))
        self.assertEqual(proj2["fairshare_factor"], 0.02)
        self.assertTrue(proj2["member"])
        self.assertEqual(proj2["partitions"]["normal"]["waiting_jobs"], 1)
        proj1 = accounts["proj1"]
        self.assertEqual((proj1["compared_as"], proj1["usage_to_share"]), ("proj1", 0.5))
        self.assertFalse(proj1["member"])
        self.assertEqual(proj1["partitions"]["normal"]["running_nodes"], 8)
        self.assertEqual(model["not_found"], ["nope"])

    def test_account_that_used_nothing(self):
        proj3 = by_name(build_with("fairshare")["accounts"], "account")["proj3"]
        self.assertEqual((proj3["usage"], proj3["level_fs"], proj3["fairshare_factor"]), (0.0, None, 1.0))


class Waits(unittest.TestCase):
    def test_waits(self):
        model = build_with("waits", accounts=["proj1", "proj2"])
        normal = by_name(model["partitions"])["normal"]
        # A job that started before the period and one that is still pending are left out.
        self.assertEqual((model["days"], normal["jobs"]), (7, 23))
        self.assertEqual(normal["median"], 0.5)
        accounts = by_name(normal["accounts"], "account")
        self.assertEqual(accounts["proj1"]["median"], 0.5)
        self.assertEqual((accounts["proj2"]["median"], accounts["proj2"]["over_24h"]), (52.0, 0.909))
        self.assertEqual(normal["longest_waits"][0]["account"], "proj2")

    def test_period(self):
        normal = by_name(build_with("waits", days=30)["partitions"])["normal"]
        self.assertEqual(normal["jobs"], 24)


class Access(unittest.TestCase):
    def test_access(self):
        model = build("access", "live")
        partitions = by_name(model["partitions"])
        self.assertTrue(partitions["normal"]["can_submit"])
        self.assertEqual(partitions["normal"]["accounts"], ["proj2"])
        self.assertEqual(partitions["normal"]["qos"], ["normal"])
        # proj3 is only associated with the xfer partition; its `stop` QoS lets no job run.
        self.assertEqual(partitions["xfer"]["accounts"], ["proj2", "proj3"])
        self.assertEqual(partitions["xfer"]["qos"], ["normal"])
        self.assertFalse(partitions["big"]["can_submit"])
        self.assertIn("accounts", partitions["big"]["reason"])
        self.assertIn("Unix groups", partitions["staff"]["reason"])


class Scopes(unittest.TestCase):
    def test_only_configuration_is_published(self):
        self.assertEqual([p.name for p in probes.published()],
                         ["partitions", "nodetypes", "nodes", "filesystems", "versions"])
        for probe in probes.PROBES.values():
            self.assertEqual("intended" in probe.sources, probe.scope == "config")

    def test_every_field_that_is_described_exists(self):
        # The descriptions are what an agent reads, so they must not go stale.
        for probe in probes.PROBES.values():
            model = probe.build(System(ALPHA), "live", False)
            for path in probe.fields:
                self.assertTrue(present(model, path.split(".")), "%s: %s" % (probe.name, path))

    def test_missing_fixture_output_is_an_error(self):
        with self.assertRaises(ProbeError):
            System(ALPHA).run("no-such-command", ["false"])


class Generate(unittest.TestCase):
    def test_tables_and_one_results_file_that_renders_them(self):
        import contextlib
        import io
        import json
        import tempfile
        import cli
        with tempfile.TemporaryDirectory() as root, contextlib.redirect_stdout(io.StringIO()):
            cluster = os.path.join(root, "alpha")
            cli.generate(System(ALPHA), cluster)
            names = [p.name for p in probes.published()]
            self.assertEqual(sorted(os.listdir(cluster)),
                             sorted([name + ".md" for name in names] + ["results.json"]))
            with open(os.path.join(cluster, "results.json")) as handle:
                results = json.load(handle)
            self.assertEqual(list(results["probes"]), names)
            for key in ("generated", "max_age_days"):
                self.assertIn(key, results)
            self.assertNotIn("host", results)
            # The tables carry no date, and are exactly what --render makes from results.json.
            cli.render(True, root)
            with open(os.path.join(cluster, "partitions.md"), "a") as handle:
                handle.write("edited by hand\n")
            with self.assertRaises(ProbeError):
                cli.render(True, root)
            cli.render(False, root)
            cli.render(True, root)

    def generated(self, fixture):
        """The artifacts generated from fixture, as {file name: content}."""
        import contextlib
        import io
        import tempfile
        import cli
        with tempfile.TemporaryDirectory() as out, contextlib.redirect_stdout(io.StringIO()):
            cli.generate(System(fixture), out)
            files = {}
            for name in sorted(os.listdir(out)):
                with open(os.path.join(out, name)) as handle:
                    files[name] = handle.read()
            return files

    def test_generating_again_gives_the_same_artifacts(self):
        self.assertEqual(self.generated(ALPHA), self.generated(ALPHA))

    def test_order_of_names_in_the_configuration_does_not_matter(self):
        # Slurm gives no meaning to the order of AllowQos or of the QoS that a
        # QoS preempts, so two systems that differ only in that order must
        # give the same artifacts.
        import re
        import shutil
        import tempfile

        def system(root, reverse):
            def order(names):
                names = names.split(",")
                return ",".join(reversed(names) if reverse else names)
            fixture = os.path.join(root, "reversed" if reverse else "written")
            shutil.copytree(ALPHA, fixture)
            for name in ("slurm.conf", "scontrol-partition.txt"):
                path = os.path.join(fixture, name)
                with open(path) as handle:
                    text = handle.read()
                with open(path, "w") as handle:
                    handle.write(re.sub(r"(?i)(AllowQos=)(\S+)",
                                        lambda m: m.group(1) + order(m.group(2)), text))
            path = os.path.join(fixture, "sacctmgr-qos.txt")
            with open(path) as handle:
                text = handle.read()
            # The fixture's big QoS preempts one QoS: give it two.
            self.assertIn("|0|normal||", text)
            with open(path, "w") as handle:
                handle.write(text.replace("|0|normal||", "|0|%s||" % order("normal,stop")))
            return fixture

        with tempfile.TemporaryDirectory() as root:
            written, reversed_ = system(root, False), system(root, True)
            with open(os.path.join(written, "slurm.conf")) as a, \
                    open(os.path.join(reversed_, "slurm.conf")) as b:
                self.assertNotEqual(a.read(), b.read())
            artifacts = self.generated(written)
            self.assertIn('"stop"', artifacts["results.json"])
            self.assertEqual(self.generated(reversed_), artifacts)


def present(value, path):
    """Whether a field path such as partitions[].nodes.pool exists in a model."""
    if not path:
        return True
    key, rest = path[0], path[1:]
    if key.startswith("<"):
        return bool(value) and all(present(item, rest) for item in value.values())
    many = key.endswith("[]")
    key = key[:-2] if many else key
    if not isinstance(value, dict) or key not in value:
        return False
    if many:
        return bool(value[key]) and all(present(item, rest) for item in value[key])
    return present(value[key], rest)


if __name__ == "__main__":
    unittest.main()
