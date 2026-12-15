"""Experiment budget for the rerun specified in HYPOTHESES.md.

The hypotheses commit is the parent of the code that produces results.
Do not edit the confirmatory list after looking at this run's metrics.
"""

HYPOTHESES_COMMIT = "453a05b0d36e053344158af6c5ef1521fbc8c0e2"

# 20 training seeds. Evaluation uses 240 shared episodes (12 per seed).
TRAIN_SEEDS = tuple(range(20))
N_EVAL = 240
EVAL_EPISODE_BASE = 100000
PROBE_TRAIN_SEEDS = tuple(range(100, 120))
PROBE_TEST_SEEDS = tuple(range(200, 220))
AS_TUNE_EPISODES = 20
ABLATION_SEEDS = (0, 1, 2, 3, 4)

SIM_LEVELS = 4096
SIM_ANCHOR = 2000
SIM_QUEUE = 512
SIM_POOL = 65536
SIM_MAX_ID = 500000

EVENTS_PER_STEP = 8
EPISODE_STEPS = 30
BURN_IN = 200
INV_LIMIT = 5
PHI = 0.1
FEE = 0.0
LATENCY = 0
QUOTE_SIZE = 1

# 100x the previous environment-step budget of 6 x 160.
PPO_UPDATES = 600
PPO_ROLLOUT = 160
PPO_EPOCHS = 2
PPO_MINIBATCH = 128
PPO_LR = 3e-4
PPO_GAMMA = 0.99
PPO_LAMBDA = 0.95
PPO_CLIP = 0.2
PPO_ENTROPY = 0.01

JEPA_STEPS = 400
JEPA_EPOCHS = 8
JEPA_BATCH = 256
JEPA_LR = 1e-3
JEPA_LATENT = 16
JEPA_REGIME_DIM = 4
JEPA_WINDOW = 8
# Steps between the end of the context window and the start of the target window.
# The target has the same length as the context and does not overlap it.
JEPA_LEAD = 8
JEPA_LEADS = (0, 8, 16)
JEPA_EMA = 0.99
JEPA_HIDDEN = 64
VICREG_VAR = 1.0
VICREG_COV = 0.1
ORTHO_WEIGHT = 0.1
CLIFF_WEIGHT = 0.1

# None pulls the quote. Negative offsets improve the touch (inside a wide spread).
OFFSETS = (None, -2, -1, 0, 1, 2, 4, 8)

AS_GAMMA = (1e-3, 3e-3, 1e-2, 3e-2, 0.1)
AS_K = (1.0, 1.5, 4.0)
LIN_BASE = (0, 1)
LIN_KAPPA = (0.0, 1.0, 2.0)

FIT_WINDOW = (34200.0, 37800.0)
VAL_WINDOW = (37800.0, 39600.0)
TEST_WINDOW = (39600.0, 41400.0)
REPLAY_WINDOW = (41400.0, 43200.0)
OOD_WINDOW = (54000.0, 54900.0)

MIN_EVENT_DT = 1e-3
N_FIT_RESTARTS = 4
MASTER_SEED = 20261214
LOBSTER_TICK = 100
N_WORKERS = 4

MESSAGE_NAME = "AAPL_2012-06-21_34200000_57600000_message_10.csv"
ORDERBOOK_NAME = "AAPL_2012-06-21_34200000_57600000_orderbook_10.csv"
LOBSTER_REPO = "totalorganfailure/lobster-data"
LOBSTER_SUBDIRS = (
    "LOBSTER_SampleFile_AAPL_2012-06-21_10",
    "AAPL_2012-06-21_10",
)
