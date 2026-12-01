"""Central configuration — every knob is an environment variable (prefix MES_).

Defaults are chosen so the whole system runs on a laptop with zero setup:
SQLite database, local simulator endpoints, relative folders.
"""

import secrets
from functools import lru_cache
from importlib import resources
from pathlib import Path

from pydantic import PrivateAttr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from fsmes import modules as module_registry

#: The rules a plant may name in `hold_rules` or `major_rules`: the four
#: Western Electric rules on the plotted points, and 5 - a range beyond its
#: upper limit, the moving range on an individuals chart and the sample range
#: on a sampled one. The same set
#: `fsmes.services.spc.RULE_WINDOW` keys, written here too because this module
#: must not import a service.
SPC_RULES = (1, 2, 3, 4, 5)


def _rule_list(written: str) -> tuple[int, ...]:
    """A comma list of SPC rule numbers, as the five they can be.

    Parsed rather than trusted: anything that is not one of the rule numbers
    is dropped, because the alternative is a plant refusing to start over a
    typo in a list that only ever narrows a set. `fsmes pack check` is where a
    person is told about the typo, offline, and the chart payload states what
    was actually parsed so nobody has to guess which reading applied.
    """
    rules: list[int] = []
    for part in (written or "").split(","):
        part = part.strip()
        if not part.isdigit():
            continue
        rule = int(part)
        if rule in SPC_RULES and rule not in rules:
            rules.append(rule)
    return tuple(sorted(rules))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MES_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///fsmes.db"

    # --- SQLite's one writer ----------------------------------------------
    # How long a write waits for the lock before it gives up, in
    # milliseconds. SQLite only; PostgreSQL has its own locking and is not
    # given this.
    #
    # Fifteen seconds, not the five it was. Five was chosen when reads took
    # the write lock too, so raising it would only have made a doomed wait
    # longer. Now that a read holds no write lock, the only thing a writer
    # ever waits for is another writer, and the longest of those on a plant
    # is the hourly retention prune deleting a batch of tag history. This is
    # not a number a healthy plant reaches; it is the margin before the MES
    # decides it cannot record the plant's own production, and that decision
    # should be slow.
    sqlite_busy_timeout_ms: int = 15_000

    # --- Shadow mode ------------------------------------------------------
    # The MES watches a real plant and can change nothing in it. On: it reads
    # the OPC UA tags and books production exactly as it would in charge, and
    # every path that could change anything outside its own database is shut
    # - no PLC write-back, no live ERP, no MQTT publish, and nothing about
    # this plant sent off the box. This is how a plant runs it beside the MES
    # already in charge there without the two of them fighting.
    #
    # Read once at start-up and never toggled at runtime: leaving shadow mode
    # is a restart with this setting changed, and the API records that in the
    # audit trail. `fsmes.shadow.REGISTER` lists every outbound path and what
    # this does to each; docs/operate/shadow-mode.md is the page.
    shadow: bool = False

    log_level: str = "INFO"
    log_dir: Path = Path("logs")

    api_host: str = "127.0.0.1"
    api_port: int = 8000

    # --- One plant on more than one box -----------------------------------
    # Off is one box, and nothing below is read: no lease row is written, no
    # lease row is looked at, and the single-box SQLite demo is untouched.
    # On, every node of this plant runs the API and exactly one of them holds
    # each of the roles in `fsmes.domain.leases.ROLES`. Decision 0042.
    redundancy: bool = False
    # What this node calls itself in the lease row, on the dashboard and in
    # `fsmes plant status`. Unset means this box and the port it serves on,
    # which is a fact rather than a guess; `--node a` names it deliberately.
    node_id: str = ""
    # How long a role stays held without a renewal. The holder renews every
    # third of this, so it has two more tries before anybody may take over;
    # a failover therefore costs at most about one lease plus a poll.
    lease_seconds: float = 10.0

    # --- Which plant is this ----------------------------------------------
    # What this plant is called, everywhere a reader can see: /health,
    # /shadow, the metrics labels, the dashboard header, `fsmes info`, the
    # backup manifest and every namespace event. `fsmes plant <name> run`
    # sets it from the registry; a plant sets it itself.
    #
    # Validated as a code, not free text: it is published as one segment of
    # the namespace topic, and a name that had to be cleaned up there would
    # stop matching the one on this plant's own screens. Required for every
    # profile but `laptop`, where it defaults to the demo plant's own name -
    # see `fsmes.identity`.
    plant_name: str = ""
    # The deployment shape, from docs/design/m8-packs-and-fleet.md §7:
    #   laptop - one process, SQLite, the evaluation profile
    #   plant  - a real plant: PostgreSQL, several processes
    #   fleet  - a plant node with a console over it
    # It is what lets a plant node say "I am a plant, not a laptop" in one
    # word, to its own start-up checks and to anything reading it.
    plant_profile: str = "laptop"
    # What time zone this plant works in, as an IANA name (Europe/Berlin).
    # Every wall-clock boundary the MES draws is drawn here: the shift
    # calendar, "today" on a gauge register, the clock on every screen.
    # Empty means this machine's own zone, and `fsmes info`, /health and the
    # screens all say it was defaulted rather than chosen.
    plant_timezone: str = ""

    # --- This plant's own words -------------------------------------------
    # What this plant calls things, as JSON: the product's display term ->
    # the plant's own word. `{"work order": "job"}` puts "job" on the screens
    # and in the reports of a plant that says job.
    #
    # Display only, and the boundary is load-bearing (decision 0022 clause 3):
    # it may not rename a state, a KPI, a capability, a role, an event kind or
    # anything a topic or an API field is built from, because two plants whose
    # events mean different things while saying the same word are two plants a
    # fleet view compares as though they were one. The refusal lives in
    # `fsmes pack check`, which is where the words are written; this setting is
    # what a checked pack compiles to, and it is checked here for shape only.
    words: str = "{}"

    # Signs session tokens. Generated per process if unset — fine for a laptop,
    # but a real deployment must set it (otherwise a restart logs everyone out,
    # and scaled-out API instances won't accept each other's tokens).
    secret_key: str = ""
    # True when nothing set the key and `get_settings` invented one, so the
    # start-up check can still say that nothing set it.
    _secret_key_invented: bool = PrivateAttr(default=False)
    token_ttl_seconds: int = 12 * 3600  # one shift
    # Seed/bootstrap credentials for the built-in accounts.
    admin_password: str = "admin"
    operator_password: str = "operator"

    opc_endpoint: str = "opc.tcp://127.0.0.1:4840/mes-twin/sim"
    opc_namespace: str = "urn:mes-twin:sim"
    tag_map_file: Path = Path("config/tag_map.json")

    # Where the 3D line view gets its geometry. Optional: a line with no entry
    # is laid out from its routing order, so the view works before anyone draws
    # anything.
    line_layout_file: Path = Path("config/line_layout.json")

    # What the simulated floor does that no PLC reports: which gauge takes a
    # reading, how far the drifting one is out, which stops it labels from
    # the plant's vocabulary, and how it dispositions a non-conformance.
    # Optional, and unset on every real plant: a floor with no script records
    # what the tag said, names no gauge and labels nothing, which is exactly
    # what it did before scripts existed. See `fsmes.sim.measurement`.
    floor_script_file: Path | None = None

    # Client security. Empty means anonymous and unencrypted, which is all the
    # bundled simulator needs. A real server (KEPServerEX and friends) usually
    # offers only SignAndEncrypt with a named user, e.g.
    #   MES_OPC_SECURITY=Basic256Sha256,SignAndEncrypt
    # The certificate is minted on first use if the paths do not exist.
    opc_security: str = ""
    opc_user: str = ""
    opc_password: str = ""
    opc_cert_dir: Path = Path("certs")
    opc_application_uri: str = "urn:mes-twin:agent"

    # CSV replay (fsmes run-opc-sim --replay): the KepSim line's generated tables.
    replay_dir: Path = Path("labs/kepsim/out")

    # --- Inbound events (fsmes inbound watch) ------------------------------
    # The second front door, beside the OPC agent: downtime labels, quality
    # results and counts that people typed into some other system. One inbox
    # folder per event type under this root, plus processed/ and rejected/.
    inbound_dir: Path = Path("inbound")
    # What this plant's columns are called, mapped onto the inbound contract.
    # Config, not code: a new supplier is a new mapping, never a new release.
    # The packaged example maps the demo plant's own CSV shape.
    inbound_mapping_file: Path = Path("config/inbound_mapping.json")
    inbound_poll_seconds: float = 10.0
    # The SQL poller (`fsmes inbound poll-sql`): this plant's own read-only
    # queries against systems it already has, one per event type, with the
    # connection, the SQL, the column mapping and the cursor column. Config,
    # not code, and emphatically so: the query belongs to whoever owns the
    # system being read. The packaged example reads a SQLite file the docs
    # tell you how to make, and names no product.
    inbound_sql_file: Path = Path("config/inbound_sql.json")

    # --- A game factory as a plant (fsmes run-satisfactory) -----------------
    # The folder of poll files a Ficsit Remote Monitoring poller writes, one
    # `YYYY-MM-DD.jsonl[.gz]` per day. Read only; empty means this plant has
    # no such feed and the reader is not started. `~` is allowed.
    # One sentence about where this plant's data comes from, drawn on every
    # screen when set. Empty on a plant that is what it looks like.
    source_note: str = ""
    satisfactory_feed_dir: str = ""
    # How often the poller asks the game. Each poll vouches for this long
    # after it; a gap longer than `satisfactory_gap_polls` of these is time
    # nobody could see, never downtime.
    satisfactory_poll_seconds: float = 60.0
    satisfactory_gap_polls: float = 2.5
    # A building absent from this many consecutive unpaused polls of the same
    # save has been torn down, and is retired - history kept - until it is
    # listed again.
    satisfactory_torn_down_polls: int = 5
    # The area (an equipment code from the plant's own master data) that a
    # building placed after the pack was written gets its work centre under.
    # Empty, or not in the plant, and the new work centre stands on its own.
    satisfactory_area: str = ""

    # --- Inbound over MQTT (fsmes inbound subscribe) -----------------------
    # The other half of the unified namespace: this MES listening to the
    # broker it already publishes to. Tag values (a gateway's counter, state
    # word or process value) are wired in the `mqtt` section of the tag map,
    # beside the OPC machines; inbound events are the streams in the mapping
    # file above that name a `topic`.
    # Off by default: a plant with no broker should not have a worker trying
    # to reach one. `mqtt` needs the [mqtt] extra, the publisher's.
    inbound_mqtt_mode: str = "off"  # off | mqtt
    inbound_mqtt_broker_url: str = "mqtt://127.0.0.1:1883"
    inbound_mqtt_username: str = ""
    inbound_mqtt_password: str = ""
    # A different id from the publisher's on purpose. Brokers disconnect the
    # older session when two clients share an id, so one id for both workers
    # would have them evicting each other all shift.
    inbound_mqtt_client_id: str = "fsmes-inbound"
    inbound_mqtt_qos: int = 1
    # What this plant calls the broker, as its operators would say it out
    # loud: `uns`, `gateway:line1`, `nodered`. It is written onto every unit
    # booked and every state set from a broker message, so a person reading
    # the production log a month later can see which pipe it came down.
    # Empty means `mqtt:<the broker's host>`, which is a description rather
    # than a name — set it. Inbound *events* carry their own source, from the
    # stream's mapping; this names the tag values.
    inbound_mqtt_source: str = ""
    # How often the subscriber says what it has taken in. It is a worker with
    # no end, so the report is the only way to see it working.
    inbound_mqtt_report_seconds: float = 60.0

    erp_mode: str = "rest"  # rest | file | erpnext | off
    erp_base_url: str = "http://127.0.0.1:8001"
    erp_inbox: Path = Path("erp_exchange/inbox")
    erp_outbox: Path = Path("erp_exchange/outbox")
    erp_archive: Path = Path("erp_exchange/archive")
    erp_poll_seconds: float = 5.0
    # The ERP's parts list, as the repair order's close form offers it. A file
    # connection reads it from this JSON file (a list of {code, name, unit,
    # in_stores}); the other connections ask the ERP. The MES holds what it
    # read in memory for this many minutes and writes none of it down.
    erp_parts_file: Path = Path("erp_exchange/parts.json")
    erp_parts_copy_minutes: float = 5.0

    # --- What this plant asks of the link to its ERP ----------------------
    # Every one of these was a literal in the source until the configuration
    # audit of 2026-09-21 named it (rows S1-S4, S6 and S7), and **every
    # default below is the literal that was there**, so a plant that writes
    # none of them behaves exactly as it did. They arrive as `[erp]` keys in
    # plant.toml; `fsmes pack check` validates their ranges.
    #
    # What is not here, deliberately: the ERP contract's own field names and
    # shapes, and what the MES does with a refusal. Those are the product's -
    # a plant that changed one would send a document meaning something nobody
    # else means by it.
    #
    # The identical three retry numbers live again in `fsmes.services.uns`
    # (audit row C8). They are not merged and must not be: the namespace
    # broker on this site and the ERP across a VPN are two systems, two
    # outages and two retry policies, and a plant that widened one because
    # its ERP has a weekly maintenance window would not mean to widen the
    # other.

    # How many times one confirmation is offered before it is dead and a
    # person decides, and the backoff between attempts.
    erp_max_attempts: int = 8
    erp_base_backoff_s: int = 5
    erp_max_backoff_s: int = 3600

    # Which ERP order statuses this MES will take an order in, as a comma
    # list of the ERP's own words. ERPNext's vocabulary, which sites
    # customise; the MES reading it as an order-release policy is what makes
    # it the plant's.
    erp_open_statuses: str = "Not Started,In Process"

    # When a number the ERP hands back is the number that was sent. Frappe
    # returns a Float rounded to the site's float precision, which is two
    # decimals on some sites and four on others.
    erp_float_rel_tol: float = 1e-3
    erp_float_abs_tol: float = 0.01

    # How long this plant waits on one request to a system it does not own.
    erp_http_timeout: float = 30.0
    erp_rest_timeout: float = 10.0

    # The priority an ERP order that carries none inherits. Lower is more
    # urgent. The ERPNext connector deliberately sends no priority, because
    # inventing one at the edge would outrank this plant's own dispatch
    # ordering with a number nobody set; this is where the number it gets
    # instead is chosen.
    erp_default_order_priority: int = 50

    # The slack `fsmes erp validate` allows between `machine_seconds` and the
    # time the step was open, in seconds. Read at start-up and not on the
    # Configuration page: that command reads files and no database, so there
    # is no session to read a live value through and nothing that could put
    # one in force while it runs.
    erp_confirmation_seconds_tolerance: float = 1.0

    # --- ERPNext (erp_mode=erpnext) ---------------------------------------
    # The bench serving this URL may host several sites; erpnext_site is sent
    # as the Host header to pick one. Leaving it empty uses the default site,
    # which on a shared bench is somebody else's company.
    erpnext_base_url: str = "http://localhost:8090"
    erpnext_site: str = "mes.localhost"
    erpnext_user: str = "Administrator"
    erpnext_password: str = "admin"
    # Token auth is preferred for a long-running worker; set both to use it.
    erpnext_api_key: str = ""
    erpnext_api_secret: str = ""
    # Which company's work orders to import. Empty means every company on the
    # site, which is what a single-company ERPNext wants; a shared bench must
    # set this or one company's MES runs another company's orders.
    erpnext_company: str = ""
    # Post finished quantities as real Manufacture stock entries. Turn off to
    # record what the MES counted without moving ERPNext's stock.
    erpnext_post_stock_entry: bool = True
    # Which ERPNext items are spare parts: one item group. And the warehouse
    # whose count the close form shows; empty means every warehouse ERPNext
    # holds the part in, added up.
    erpnext_parts_group: str = "Spare Parts"
    erpnext_parts_warehouse: str = ""

    # --- The outbox as an event log ---------------------------------------
    # The outbox carries ERP confirmations and, when this is on, the plant
    # events no ERP asked for: equipment state changes, order holds and
    # resumes. They are what a unified namespace, a historian or a Node-RED
    # flow reads. The ERP sync ignores them; it selects the kinds its own
    # contract can parse.
    # Turning this off keeps the log to what the ERP is owed - one row per
    # operation and per order instead of one per state change - at the cost
    # of a namespace that shows only the ERP's half of the plant.
    outbox_domain_events: bool = True

    # --- Unified namespace (fsmes uns publish) ----------------------------
    # The MES's outbox, relayed to an MQTT broker as JSON under an ISA-95
    # topic tree. Off by default: a plant that has no broker should not have
    # a worker trying to reach one.
    #   mqtt  - a real broker (needs the [mqtt] extra)
    #   log   - build and log every topic and payload, publish nothing.
    #           The way to see the topic tree before a broker exists.
    #   off   - `fsmes uns publish` refuses to start
    uns_mode: str = "off"  # off | mqtt | log
    uns_broker_url: str = "mqtt://127.0.0.1:1883"
    uns_username: str = ""
    uns_password: str = ""
    # Identifies this MES to the broker. Brokers disconnect the older session
    # when two clients share an id, so a plant running two MES instances must
    # set this per instance.
    uns_client_id: str = "fsmes"
    # Everything the MES publishes hangs under this. `umh/v1` puts it in a
    # United Manufacturing Hub namespace; `plant` or `mes` are fine elsewhere.
    uns_topic_prefix: str = "umh/v1"
    # The top two levels of the tree. Empty means "use the enterprise and site
    # the equipment model already holds"; a level the MES does not hold at all
    # is published as the literal `unknown`, never guessed and never dropped.
    uns_enterprise: str = ""
    uns_site: str = ""
    # The schema segment before the event name, UMH's `_historian` convention.
    # One schema, because one kind of thing is published: MES events.
    uns_schema: str = "_mes"
    # At-least-once: the outbox already retries, and a duplicate is harmless
    # because every payload carries the event id a consumer dedupes on.
    uns_qos: int = 1
    # Events are not retained by default. A retained event is replayed to
    # every new subscriber as though it had just happened, which is a lie
    # about the present the moment anyone reconnects.
    uns_retain: bool = False
    # How long to wait between cycles when the plant is quiet. A cycle that
    # fills its batch without a failure does not wait at all, so a backlog
    # after an outage drains at the broker's speed rather than at
    # uns_batch / uns_poll_seconds.
    uns_poll_seconds: float = 2.0
    # How many due events one cycle publishes before going back for more.
    uns_batch: int = 200
    # How many of those are in flight at once. QoS 1 waits for the broker to
    # acknowledge each publish, so one at a time is one network round trip
    # per event. Keep this under the client's own in-flight limit (paho, and
    # so aiomqtt, allows 20 by default); 1 publishes strictly one at a time.
    uns_inflight: int = 10

    sim_speed: float = 1.0
    # How often the agent asks the OPC server what changed. This is the
    # plant's observation resolution: nothing shorter than a couple of these
    # can be seen at all. 500 ms is right for a real line, but a replay at
    # 60x compresses a 12-second jam into 200 ms, so a scored run turns this
    # down in proportion to its speed rather than blaming the MES for
    # missing what it was never sampled fast enough to catch.
    opc_publish_ms: int = 500

    # How often the agent asks the server whether the session is still alive,
    # counted in publish intervals. Three is about a second and a half on a
    # real line - long enough not to add traffic, short enough that the gap
    # between "the link died" and "the MES noticed" stays small and is
    # reported rather than guessed (decision 0030).
    #
    # It is a *positive* check, not an inference from silence: OPC UA
    # publishes on change, so a machine standing idle sends nothing for an
    # hour and is perfectly connected. Anything below one second is treated
    # as one second; a plant that needs it faster than that has a different
    # problem.
    opc_health_periods: int = 3

    # A simulated plant that was paused - its processes stopped in place, or
    # the box asleep - and is now awake again. Seconds of silence after which
    # waking is treated as a pause rather than a slow tick: the replay
    # resumes from now instead of playing the paused time in one burst, and
    # the reader records the paused stretch as time nobody watched (decision
    # 0030) instead of carrying each machine's last state through it. Zero,
    # the default, is off: every replay and every reader behave exactly as
    # they always have. The crew's lab sets it (MES_WAKE_GAP_SECONDS) because
    # it pauses its plant every night; a scored run or a recorded scene never
    # should. Keep it well above the health check (a few seconds) - a minute
    # or more.
    wake_gap_seconds: float = 0.0

    # Tag history is evidence: kept this many days, then pruned hourly by the
    # API process in batches. Zero keeps everything. Bookings, states, checks
    # and the audit trail are never pruned.
    tag_retention_days: float = 14.0

    # One plant, many OPC servers: a JSON list of
    #   {"endpoint": ..., "tag_map": ..., "namespace": ...}
    # runs one agent per entry in the one agent process, each with its own
    # tag map. Empty means the single opc_endpoint above.
    opc_endpoints: str = ""

    # --- The coverage floor (fsmes.services.coverage) ---------------------
    # How much of a window this MES must have watched before it will report a
    # KPI for it, as a share between 0 and 1. Pack data, not code: it is
    # `[oee] coverage_floor` in plant.toml, and this is where it lands.
    #
    # **Zero is the default and it means no floor** — every figure prints with
    # its coverage beside it and nothing is withheld. There is no silent
    # default floor: a number vanishing off a screen because of a threshold
    # nobody chose is its own kind of dishonesty. A plant that writes a floor
    # is asking, deliberately, to be told *unknown* with the ledger attached
    # rather than shown a figure measured over eleven minutes of a shift.
    oee_coverage_floor: float = 0.0

    # The least observed time this MES will divide by. Below it, no rate, no
    # OEE and no availability is reported for a window at all - the answer is
    # unknown with the ledger saying why, rather than a figure measured over
    # four seconds. `[oee] min_observed_seconds`, and beside `coverage_floor`
    # on purpose: both are this plant saying how little evidence is too little,
    # and the argument that made one of them a key makes the other one too.
    # Ten seconds is the literal `fsmes.services.coverage` shipped.
    oee_min_observed_seconds: float = 10.0

    # --- Which SPC rules raise a hold (fsmes.services.spc) ----------------
    # Decision 0036: **the chart draws and records every rule; the plant
    # chooses which of them raise a hold.** A comma list of Western Electric
    # rule numbers, and `[quality] hold_rules` in plant.toml is where it comes
    # from.
    #
    # All four is the default and is what this product has always done, so a
    # plant that writes nothing behaves exactly as it does now. The numbering
    # itself is never the plant's: a plant that renumbered the rules would
    # publish `SpcSignal.rule = 3` meaning something nobody else means by it.
    #
    # An empty value is a real answer - record and draw every rule, raise a
    # hold on none - and is never silent: the chart states which rules raise a
    # hold on this plant whatever this holds.
    quality_hold_rules: str = "1,2,3,4"

    # --- This plant's own quality numbers (fsmes.services.spc, .gauges,
    # --- .coa, .serialization, .quality) ---------------------------------
    # Every one of these is a judgment that was a literal in the source until
    # the configuration audit of 2026-09-21 named it, and **every default
    # below is the literal that was there**, so a plant that writes none of
    # them behaves exactly as it did. They arrive as `[quality]` keys in
    # plant.toml; `fsmes pack check` validates their ranges and the two pairs
    # that have to stay in order.
    #
    # What is not here, deliberately: the Western Electric rule numbers and
    # their windows, the four dispositions, and the arithmetic behind Cp, Cpk
    # and Pp. Those are the product's, because a plant that changed one would
    # publish a figure meaning something nobody else means by it.

    # Which rules open a *major* non-conformance rather than a minor one. The
    # two words themselves come from the plant's severity vocabulary; this is
    # which rule earns which.
    quality_major_rules: str = "1"

    # The Cpk at which a process is called capable, and the one below it at
    # which it is called marginal. Only the English word beside the figure
    # moves: the Cpk is arithmetic and is the same number on every plant.
    quality_cpk_capable: float = 1.33
    quality_cpk_marginal: float = 1.0

    # The fewest readings control limits are drawn from, and how far back a
    # chart and the rules look.
    quality_spc_min_points: int = 12
    quality_spc_history: int = 200

    # The gauge rule of ten and its floor of four. AIAG says 10:1, ANSI Z540
    # says 4:1, and a plant follows one standard for every gauge it owns.
    quality_gauge_ratio_adequate: float = 10.0
    quality_gauge_ratio_floor: float = 4.0

    # The interval a newly registered gauge gets when nobody says otherwise.
    # Each gauge's own interval is the engineer's and is untouched by this.
    quality_gauge_default_interval_days: int = 365

    # How many serials a pallet certificate prints before it says how many
    # more there are.
    quality_coa_serials_listed: int = 200

    # How many digits a generated serial carries after its prefix. The hyphen
    # between them stays the product's: `next_serial`'s recovery scan reads
    # `PREFIX-digits` to find where a plant's own numbering had got to, and a
    # plant that changed the separator would restart from one over serials it
    # had already issued.
    quality_serial_digits: int = 6

    # What this plant calls a non-conformance on the record. The width of the
    # number after it stays the product's.
    quality_nc_code_prefix: str = "NC"

    # How deep a containment tree may go. It is also the guard that stops a
    # walk running away, so the product keeps a hard ceiling above it -
    # `fsmes.services.serialization.DEPTH_CEILING`.
    quality_containment_max_depth: int = 6

    # --- What this plant assumes, and how much of itself it shows
    # --- (fsmes.services.maintenance, .scheduling, .analysis, .calendar) ---
    # `[process]` in plant.toml. Every one of these was a literal in the source
    # until the configuration audit of 2026-09-21 named it, and **every default
    # below is the literal that was there**, so a plant that writes none of
    # them behaves exactly as it did.
    #
    # Since 2026-09-25 these are the second of three layers rather than the
    # whole answer: what a plant is running on is
    # `fsmes.services.plant_settings.value(session, "process", ...)`, which
    # reads the row Engineering's Configuration page wrote first and falls back
    # to this. They are kept as settings because a value a plant can write in
    # its pack is worth being able to read as a setting - `fsmes info` prints
    # what the environment holds - and because the two readings agreeing on a
    # plant that has edited nothing is a test.

    # How far through a plan's own interval counts as coming due. A fraction,
    # so it already scales from a weekly filter change to an annual overhaul.
    process_maintenance_due_soon_fraction: float = 0.8

    # What one unit is assumed to cost at a station with no rated cycle time,
    # and how long a maintenance job with no plan is assumed to take. Both are
    # fallbacks: a machine's own rating and a plan's own minutes always win,
    # and a schedule built on the fallback says so.
    process_default_cycle_seconds: float = 3.0
    process_default_job_minutes: float = 60.0

    # The expected duration a new maintenance plan inherits. Each plan's own
    # figure is the engineer's and is untouched by this.
    process_maintenance_plan_default_minutes: float = 30.0

    # How long a window is when a caller asks for none - the source called it
    # *a shift* - and the window lengths every time picker offers, as a comma
    # list of hours. A plant on twelve-hour shifts answers 12 and offers its
    # own five; every payload states the `requested_hours` it was given, so
    # nothing downstream reads either of these as a fact about a window.
    process_default_report_hours: float = 8.0
    process_report_windows: str = "0.25,1,8,24,168"

    # How many machines one Gantt draws. The payload states `machines_shown`
    # beside `machines_total`, so moving this hides nothing.
    process_gantt_screenful: int = 12

    # How far back `shift=previous` looks for a shift that has ended. Two
    # weeks covers a plant that ran nothing over a shutdown; a seasonal plant
    # with a six-week one answers differently, and the refusal sentence quotes
    # whatever this says.
    process_previous_shift_horizon_days: int = 14

    # The working week a shift pattern gets when it names no days. The format
    # is the product's - seven flags, Monday first - and which mask is the
    # default is the plant's, because Sunday to Thursday is a real week.
    process_working_week_mask: str = "1111100"

    # How far ahead the schedule board looks when nobody says.
    process_schedule_default_horizon_hours: float = 24.0

    # --- How hard this plant argues with what it talks to
    # --- (fsmes.integrations.opc.agent, fsmes.services.uns, .triggers) ----
    # `[controls]` in plant.toml, and the same three layers as `[process]`
    # above. Not *where* the OPC server or the broker is - that is
    # `opc_endpoint` and `uns_broker_url`, one line of plumbing each - but how
    # long to keep trying and how densely to sample, which is the controls
    # engineer's tuning. Every default is the literal that was in the source.

    # How many times the OPC agent retries booking a batch of readings, and
    # the first wait between attempts, doubling each time. Readings a machine
    # sent are not dropped without trying: house rule 1, read the other way.
    controls_opc_book_attempts: int = 4
    controls_opc_book_backoff_s: float = 0.5

    # The namespace outbox's retry policy: how many attempts before a
    # publication is recorded dead, the first wait, and the ceiling the
    # doubling curve stops at. Dead is never deleted - what this changes is
    # how long the plant keeps trying before a person has to decide.
    #
    # `fsmes.services.erp` holds the same three numbers for the ERP outbox and
    # they are deliberately not merged: one plant's broker and one plant's ERP
    # have different maintenance windows, and a single policy would make one of
    # the two wrong. They are `[erp]`'s to name if they are ever made keys.
    controls_uns_max_attempts: int = 8
    controls_uns_base_backoff_s: int = 5
    controls_uns_max_backoff_s: int = 3600

    # How often a running agent re-reads the approved triggers, which is how
    # fast an approval on screen reaches the machines, and the cooldown a newly
    # drafted trigger inherits. Each trigger's own cooldown is the engineer's.
    controls_trigger_reload_seconds: float = 30.0
    controls_trigger_default_cooldown_seconds: float = 300.0

    # How much slower the rest of a machine's tags are sampled than the ones
    # the MES reasons about, as a multiple of `opc_publish_ms`, and the floor
    # under that interval. A ratio, so it scales with each plant's publish
    # rate; what is left to answer is how much history to store. Read when the
    # agent subscribes, which is what a subscription interval can honestly be.
    controls_opc_history_ratio: int = 10
    controls_opc_min_history_ms: int = 1000

    # The agent's two cadences against one database. `POST /adjustments/{code}/
    # approve` promises a person that the agent writes within seconds, and the
    # second of these is the number that promise rests on.
    controls_opc_order_sync_seconds: float = 2.0
    controls_opc_adjustment_poll_seconds: float = 5.0

    # --- This plant's own administration numbers (fsmes.services.auth,
    # --- .walkthroughs, .agent, .assistant, .design, .drafting, .ai_status,
    # --- fsmes.api.paging) -----------------------------------------------
    # The plant-scope administration rows of the configuration audit of
    # 2026-09-21, and **every default below is the literal that was there**,
    # so a plant that writes none of them behaves exactly as it did. They
    # arrive as `[admin]` keys in plant.toml and all but two of them are
    # edited on Setup > Configuration and in force the moment they are saved;
    # `fsmes pack check` validates their ranges offline.
    #
    # What is not here, deliberately: the seven the audit called `general`
    # (the PBKDF2 iteration count, the assistant's four-sentence house style,
    # the chip counts, the lexical guide-match threshold, the GPU priority
    # list, the line-list cache and the downtime-code length). Those are the
    # product's own answers, and a plant that set one differently would be a
    # plant the product speaks to in a different voice.

    # The role an account created without one is given.
    admin_default_new_account_role: str = "operator"

    # The list envelope's default size and its hard ceiling. These two are
    # read once, when the process starts: they are published in this plant's
    # own OpenAPI document as the default and the `le=` bound of every list
    # endpoint, and a ceiling that moved under a caller holding that document
    # would make the document a lie. Editing them is a pack change and a
    # restart, and the Configuration page says exactly that.
    admin_list_default_limit: int = 50
    admin_list_max_limit: int = 500

    # The approvals panel's own page size. Not the number above: the panel has
    # no pager, so item twenty-one is simply not on the screen.
    admin_pending_approvals_page_size: int = 20

    # A recorded walkthrough's limits: how many steps, and the four lengths at
    # which the plant's own words are shortened.
    admin_walkthrough_max_steps: int = 60
    admin_walkthrough_title_chars: int = 120
    admin_walkthrough_body_chars: int = 1000
    admin_walkthrough_fill_chars: int = 200
    admin_walkthrough_tab_chars: int = 60

    # What a recorded walkthrough asks of a viewer when nobody says otherwise.
    admin_walkthrough_default_capability: str = "plant.read"

    # What one conversation with the floor agent may spend.
    admin_agent_max_rounds: int = 12
    admin_agent_session_ttl_seconds: int = 30 * 60
    admin_agent_result_limit: int = 12000

    # How much of this plant reaches a model: the assistant's facts, and the
    # design chat's three budgets.
    admin_assistant_context_chars: int = 3000
    admin_design_compress_budget: int = 2500
    admin_design_compress_source_chars: int = 12000
    admin_design_source_budget: int = 14000

    # The six local-model timeouts, named one per thing waited for. They were
    # six anonymous numbers in five files until 2026-09-25; a plant on a
    # slower GPU raises all six, and can see which one it just raised.
    admin_assistant_timeout_seconds: float = 60.0
    admin_drafting_timeout_seconds: float = 180.0
    admin_design_generate_timeout_seconds: float = 120.0
    admin_design_classify_timeout_seconds: float = 45.0
    admin_design_compress_timeout_seconds: float = 90.0
    admin_design_chat_timeout_seconds: float = 240.0

    # The shape a drafted work instruction takes. The clauses that keep the
    # draft honest are NOT here and cannot be edited away - they are in
    # `fsmes.services.drafting.INVARIANTS` and are added to whatever this
    # says. An operator is never told to adjust a reading toward the middle.
    admin_document_house_style: str = (
        "- Markdown. A one-line Purpose, then numbered Steps, then a short\n"
        '  "If it fails" section.\n'
        "- Six to ten steps. Each step is one action, in the imperative.\n"
        "- No preamble, no closing remarks, no headings above the Purpose line."
    )

    # When the AI panel calls a daily rollup late. Generous on purpose: the
    # machine it was chosen for is encrypted and regularly off overnight, so
    # "late" usually means "the machine slept", and the message says so.
    admin_ai_rollup_stale_hours: int = 40

    # How long this plant keeps the trace of what its AI did - every turn, on
    # the AI screen, behind `audit.read`. Ninety days, which is the shortest
    # window that still spans a quarter's worth of "why did it do that in
    # August"; a plant that wants the whole history sets 0 and keeps
    # everything, and one on a small disk shortens it. Pruned as rows are
    # written, so the horizon is real rather than a policy nobody runs.
    admin_ai_trace_days: int = 90

    # --- What this plant's own screens run at (`[screens]`) ---------------
    # Read by the browser, once per page load, from /dashboard/ui-settings.
    # Every default is the literal that was in the JavaScript, and the
    # JavaScript now carries no second copy of any of them: the server is the
    # one place that says what this plant's screens are set to.
    screens_floor_refresh_ms: int = 2000
    screens_floor_pending_refresh_ms: int = 30000
    screens_admin_refresh_ms: int = 8000
    screens_floor_machine_page: int = 24
    screens_floor_order_page: int = 10
    screens_floor_spec_choices: int = 200
    screens_admin_user_page_size: int = 25
    screens_admin_routing_page_size: int = 25
    screens_all_pages_limit: int = 500
    screens_all_pages_cap: int = 2000
    # 3500, which is common.js's. admin.js said 4000 in a `toast()` of its own
    # that common.js exists to replace; that copy is gone, so the product has
    # one answer rather than two files disagreeing.
    screens_toast_ms: int = 3500
    screens_input_debounce_ms: int = 250
    screens_assistant_log_entries: int = 60
    screens_assistant_fill_attempts: int = 20
    screens_assistant_fill_wait_ms: int = 150

    # --- This plant's plumbing (`[system]`) -------------------------------
    # The IT rows of the audit. Decision 0035 section 2 keeps IT outside the
    # role model - no capability, no domain - so these are listed on the
    # Administration page and written by whoever holds `users.manage`. Two of
    # the four are read once when a process starts, for reasons the keys say.
    system_fleet_health_probe_timeout: float = 3.0
    system_log_rotation_max_bytes: int = 5_000_000
    system_log_rotation_backups: int = 5
    system_local_model_name: str = "qwen3:8b"

    # --- The judgment model (fsmes.integrations.jev) ----------------------
    # A hosted model that answers fixed, typed questions about state it is
    # given and writes no text. Used in the development build loop only: the
    # run-log triage asks a battery of questions about one simulated run's
    # log, beside the local model's open-ended pass, and both are recorded.
    # Nothing in the product asks it anything, and a judgment is a proposal -
    # it may not be an input to any number the scoring harness grades.
    #
    # Off unless a key is set, and refused outright in shadow mode: the
    # register entry is `llm.jev`. The key is read from the environment or
    # the settings file the same way MES_ERPNEXT_API_SECRET is, never from
    # this repository, and it is never printed - `fsmes info` and every
    # status line say only whether one is set.
    jev_api_key: str = ""
    # Pinned, never `-latest`: a judgment stored against a moving version
    # cannot be reproduced, and the version actually served is stored with
    # every answer so a change shows up as a change rather than as noise.
    # `jev-1.13.0` is what the service answered as on 2026-09-17, measured by
    # asking: its own model list offers only `jev-latest` and `jev-preview`,
    # and a call made as `jev-latest` came back naming `jev-1.13.0`, which is
    # then accepted as a pin by name. (`jev-1.12` was the survey's example
    # and is not served.) `fsmes jev models --resolve` makes that one call
    # again, so moving this pin is a setting change and a re-validation
    # somebody asked for, not something that happens by itself.
    jev_model: str = "jev-1.13.0"
    # Empty means the client's own endpoint. Set it to point a build that
    # may not egress at something it may reach, which is how a refusing
    # installation can be shown to be refusing.
    jev_base_url: str = ""
    # One attempt, and short. The service's median is about 100 ms; the
    # client's own default of ten seconds with two retries is a thirty-second
    # worst case, and a nightly pass that hangs for half a minute has cost
    # more than the answer is worth. A timeout is recorded as "not asked".
    jev_timeout_seconds: float = 5.0

    # --- Modules ----------------------------------------------------------
    # Which modules this plant serves. Read left to right, comma-separated:
    # `all` is every module, `-<name>` switches one off, `<name>` switches one
    # on. The default is `all`, so a plant that never sets this serves exactly
    # what it served before the setting existed.
    #
    #     MES_MODULES=all,-quality          everything except quality
    #     MES_MODULES=quality,maintenance   those two, and the kernel
    #
    # A module that is off mounts no routes, serves no pages and registers no
    # agent tools. Its tables are still created and its rows are still there:
    # off means not served, not not-stored. `fsmes.modules` is the list, and
    # naming something that is not on it is refused rather than ignored.
    #
    # This is a plain setting on purpose. M8 piece 3 moves it into the plant
    # pack's `[modules]` table, which will compile down to this same string.
    modules: str = module_registry.DEFAULT

    @model_validator(mode="after")
    def _modules_exist(self) -> "Settings":
        """Refuse to start on a module list this version cannot honour.

        At start-up rather than at the first request, for the same reason
        shadow mode is checked here: a plant that believes it switched a
        module off should find out at the moment it says so, not the first
        time somebody looks for the screen.
        """
        module_registry.resolve(self.modules)
        return self

    # These two read the *compiled pack setting* and nothing else, which since
    # 2026-09-24 is the second of three layers rather than the whole answer:
    # what a plant is running on is `fsmes.services.spc.hold_rules(session)`
    # and `major_rules(session)`, which read the row its administrator edited
    # first and fall back to these. Kept because a setting a plant can write in
    # its pack is worth being able to read as a setting - `fsmes info` and a
    # status line print what the environment holds - and because the two
    # readings agreeing on a plant that has edited nothing is a test.

    def major_rules(self) -> tuple[int, ...]:
        """Which SPC rules the pack asked to open a major non-conformance
        rather than a minor one. Parsed the same way `hold_rules` is, and for
        the same reason."""
        return _rule_list(self.quality_major_rules)

    def hold_rules(self) -> tuple[int, ...]:
        """Which SPC rules the pack asked to raise a quality hold, in order."""
        return _rule_list(self.quality_hold_rules)

    def enabled_modules(self) -> tuple[module_registry.Module, ...]:
        """The modules this plant serves, in registry order."""
        return module_registry.enabled(self.modules)

    def disabled_modules(self) -> tuple[module_registry.Module, ...]:
        """The modules this plant does not serve. The other half of the
        answer, so a report of the state can state its total."""
        return module_registry.disabled(self.modules)

    @model_validator(mode="after")
    def _the_words_are_words(self) -> "Settings":
        """Refuse to start on a vocabulary that is not one.

        Shape only - that it is an object of term to word, and that no word is
        blank. What a plant may rename is decided where a pack is written, by
        `fsmes pack check`, against a protected list read from the product.
        """
        import json

        try:
            table = json.loads(self.words or "{}")
        except ValueError:
            raise ValueError(
                "MES_WORDS is not JSON. It is an object of the product's term to this "
                'plant\'s word, e.g. {"work order": "job"}.') from None
        if not isinstance(table, dict) or not all(
                isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in table.items()):
            raise ValueError(
                "MES_WORDS is an object of the product's term to this plant's word, and "
                "every word is a non-empty string.")
        return self

    @model_validator(mode="after")
    def _the_plant_says_who_it_is(self) -> "Settings":
        """Refuse to start on an identity a reader could not trust.

        Here rather than at each surface, because a plant that is only
        half-named is worse than one that did not start: the events are
        already on the broker by the time anybody notices.
        """
        from fsmes import identity

        problem = identity.check(plant_name=self.plant_name,
                                 plant_profile=self.plant_profile,
                                 plant_timezone=self.plant_timezone)
        if problem:
            raise ValueError(problem)
        if not self.plant_name and self.plant_profile == "laptop":
            # The evaluation profile's plant is the demo plant, and it has a
            # name. Set here rather than as the field default so every path
            # that builds Settings gets it - an empty name reaching the
            # namespace as `plant: null` is the bug this closes.
            self.plant_name = identity.LAPTOP_PLANT_NAME
        return self

    @property
    def secret_key_invented(self) -> bool:
        """Nothing set MES_SECRET_KEY; this process made one up at start-up."""
        return self._secret_key_invented

    @model_validator(mode="after")
    def _shadow_mode_holds(self) -> "Settings":
        """Refuse to start on a configuration shadow mode cannot honour.

        Here rather than at each adapter, because a live adapter that is
        never constructed cannot be reached by accident, by a new caller, or
        by a module somebody installs later. Every process builds Settings,
        so every process gets the same refusal.
        """
        from fsmes import shadow

        return shadow.check_settings(self)

    @model_validator(mode="after")
    def _a_redundant_plant_can_be_redundant(self) -> "Settings":
        """Refuse to start a redundant plant on a configuration that cannot
        be redundant, in one sentence each.

        Here, like shadow mode's refusal above, because every process of
        every node builds Settings - so the reader, the API and the floor all
        refuse for the same reason instead of one of them starting and the
        plant being half redundant.
        """
        if not self.redundancy:
            return self
        from fsmes import identity

        if self.database_url.startswith("sqlite"):
            raise ValueError(
                "This plant is configured to run on more than one node, but its database is "
                f"SQLite ({self.database_url.split('?')[0]}): a file cannot be shared by two "
                "boxes, so point MES_DATABASE_URL ([storage] database_url in a pack) at a "
                "PostgreSQL database, or turn MES_REDUNDANCY off.")
        # `self.secret_key`, not the environment: this validator runs before
        # `get_settings` invents a random key for a process that was given
        # none (line below `_settings`), so an empty one here means nothing
        # set it - which is the condition that matters.
        key = self.secret_key
        if not key:
            raise ValueError(
                "This plant is configured to run on more than one node, so every node has to "
                "sign session tokens with the same key: set MES_SECRET_KEY on each of them (a "
                "pack names the variable it should come from in [serve] secret_key_env), or a "
                "person signed in on one node is a stranger on the other.")
        if key.endswith(identity.LAB_KEY_SUFFIX):
            raise ValueError(
                "This plant is configured to run on more than one node but is signing session "
                f"tokens with the lab default ({key}): set MES_SECRET_KEY to a secret of your "
                "own on every node, because the lab default is in the source of this package "
                "and anybody can mint a session with it.")
        if self.lease_seconds < 2:
            raise ValueError(
                f"MES_LEASE_SECONDS ([redundancy] lease_seconds) is {self.lease_seconds}, "
                "which is too short to survive one slow query: a holder renews every third of "
                "it, so use 2 seconds or more (10 is the default and suits a plant on a LAN).")
        return self


def packaged_default(path: Path) -> Path:
    """The path as given if it exists; otherwise the copy the wheel carries.

    The defaults are relative (`config/tag_map.json`) because a checkout has
    them and a laptop should run with zero setup. An install from PyPI has no
    checkout, so the same files ship as package data under `fsmes/data/`.
    A path someone set deliberately is returned unchanged whether or not it
    exists: a wrong path should fail loudly, not silently use the demo's.
    """
    if path.exists() or path.is_absolute():
        return path
    candidate = resources.files("fsmes") / "data" / path.as_posix()
    try:
        if candidate.is_file():
            return Path(str(candidate))
    except (OSError, TypeError):
        pass
    return path


@lru_cache
def get_settings() -> Settings:
    from pydantic import ValidationError

    from fsmes import shadow

    try:
        settings = Settings()
    except ValidationError as exc:
        # One sentence, not a validation report: the person who set one
        # environment variable wrongly is standing next to a plant.
        plain = shadow.plain_error(exc)
        if plain is None:
            raise
        # The shadow-specific class where the sentence is about shadow mode,
        # because callers already catch it by name; the general one
        # otherwise.
        from fsmes.identity import Misconfigured

        wrong = shadow.ShadowMisconfigured if shadow.SETTING in plain else Misconfigured
        raise wrong(plain) from None
    if not settings.secret_key:
        settings.secret_key = secrets.token_urlsafe(32)
        settings._secret_key_invented = True
    for field in ("tag_map_file", "line_layout_file", "inbound_mapping_file", "inbound_sql_file"):
        if field not in settings.model_fields_set:
            setattr(settings, field, packaged_default(getattr(settings, field)))
    return settings
