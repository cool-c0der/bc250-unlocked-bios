#!/usr/bin/env python3
"""Turn RescueMei's BC250-DXEv3-CU-Unlock (branch TheBigOne, commit 8a89404)
into the flash-safe BC250CuUnlock variant.

Usage: make_cu_safe.py REPO_DIR     (edits the copy in place)

What changes, and why:
  * Factory learning never runs. On this board the capture step hard-froze
    the machine, and upstream does not count that hang as a failed attempt,
    so from flash it would repeat on every boot.
  * Factory mode (also: configuration variable missing or invalid) leaves the
    SMU completely untouched instead of staging a restore.
  * A self-disarming switch (BC250CuUnlockState) is tripped before the first
    SMU access. Linux confirms a good boot; an unconfirmed boot blocks the
    driver on the next start.
  * A volatile result record (BC250CuUnlockResult) says how far the driver got.
  * Own module name and file GUID, and the switch needs variable writes, so
    the dependency expression also waits for the variable-write protocol.

Every edit must match the upstream text exactly once, otherwise this script
stops without writing anything.
"""

import sys
from pathlib import Path

NAME = "BC250CuUnlock"
FILE_GUID = "5e0c7b1b-93d4-4c2e-a6f8-1d7b42c9e351"
UP_NAME = "MeiMeiDXEv3_SMU_CU_Unlock"
UP_GUID = "6f1c9a24-3d58-4e7b-a2c1-9f0d6b8e4417"

HELPERS = r"""//
// ---- BC250 safe variant: self-disarming switch and result record ----------
//
// State variable (non-volatile): 0 off, 1 armed (also when it is missing),
// 2 tripped for this boot, 3 blocked. The driver writes 2 before it touches
// the SMU and the operating system writes 1 back once the boot has completed.
// A start that finds 2 means the last boot never completed, so the driver
// blocks itself and stays out of the way.
//
// Result variable (volatile): two UINT32, the last stage reached and a status.
//
#define BC250_STATE_OFF      0U
#define BC250_STATE_ARMED    1U
#define BC250_STATE_TRIPPED  2U
#define BC250_STATE_BLOCKED  3U

#define BC250_STATE_NAME    L"BC250CuUnlockState"
#define BC250_RESULT_NAME   L"BC250CuUnlockResult"
#define BC250_STATE_ATTRS   (EFI_VARIABLE_NON_VOLATILE | EFI_VARIABLE_BOOTSERVICE_ACCESS | EFI_VARIABLE_RUNTIME_ACCESS)
#define BC250_RESULT_ATTRS  (EFI_VARIABLE_BOOTSERVICE_ACCESS | EFI_VARIABLE_RUNTIME_ACCESS)

#define BC250_STAGE_SWITCH_OFF      1U
#define BC250_STAGE_BLOCKED_NOW     2U
#define BC250_STAGE_BLOCKED         3U
#define BC250_STAGE_SWITCH_ERROR    4U
#define BC250_STAGE_FACTORY         5U
#define BC250_STAGE_TRIPPED         10U
#define BC250_STAGE_SMU_READY       20U
#define BC250_STAGE_REGIONS_FREE    30U
#define BC250_STAGE_PAYLOAD_IN      40U
#define BC250_STAGE_TICK_IN         50U
#define BC250_STAGE_STATE_WRITTEN   60U
#define BC250_STAGE_DONE            100U

STATIC EFI_GUID  mBc250StateGuid = {
  0x5e0c7b1a, 0x93d4, 0x4c2e, { 0xa6, 0xf8, 0x1d, 0x7b, 0x42, 0xc9, 0xe3, 0x50 }
};

STATIC
VOID
Bc250Report (
  IN UINT32      Stage,
  IN EFI_STATUS  Status
  )
{
  UINT32  Record[2];

  Record[0] = Stage;
  Record[1] = (UINT32)(Status & 0xFFFFU) | (EFI_ERROR (Status) ? 0x80000000U : 0U);
  gRT->SetVariable (BC250_RESULT_NAME, &mBc250StateGuid, BC250_RESULT_ATTRS, sizeof (Record), Record);
}

//
// Returns TRUE only when the switch was armed and is now stored as tripped.
//
STATIC
BOOLEAN
Bc250TripSwitch (
  VOID
  )
{
  EFI_STATUS  Status;
  UINTN       Size;
  UINT8       State;

  State  = BC250_STATE_ARMED;
  Size   = sizeof (State);
  Status = gRT->GetVariable (BC250_STATE_NAME, &mBc250StateGuid, NULL, &Size, &State);
  if (Status == EFI_NOT_FOUND) {
    State = BC250_STATE_ARMED;
  } else if (EFI_ERROR (Status) || (Size != sizeof (State))) {
    Bc250Report (BC250_STAGE_SWITCH_ERROR, Status);
    return FALSE;
  }

  if (State == BC250_STATE_OFF) {
    Bc250Report (BC250_STAGE_SWITCH_OFF, EFI_SUCCESS);
    return FALSE;
  }

  if (State == BC250_STATE_TRIPPED) {
    State  = BC250_STATE_BLOCKED;
    Status = gRT->SetVariable (BC250_STATE_NAME, &mBc250StateGuid, BC250_STATE_ATTRS, sizeof (State), &State);
    Bc250Report (BC250_STAGE_BLOCKED_NOW, Status);
    return FALSE;
  }

  if (State != BC250_STATE_ARMED) {
    Bc250Report (BC250_STAGE_BLOCKED, EFI_SUCCESS);
    return FALSE;
  }

  State  = BC250_STATE_TRIPPED;
  Status = gRT->SetVariable (BC250_STATE_NAME, &mBc250StateGuid, BC250_STATE_ATTRS, sizeof (State), &State);
  if (EFI_ERROR (Status)) {
    Bc250Report (BC250_STAGE_SWITCH_ERROR, Status);
    return FALSE;
  }

  Bc250Report (BC250_STAGE_TRIPPED, EFI_SUCCESS);
  return TRUE;
}

"""

GATE = r"""  //
  // BC250 safe variant: factory mode (also a missing or rejected profile)
  // leaves the SMU exactly as the firmware set it up. Anything else goes
  // through the self-disarming switch before the first SMU access.
  //
  if (Config.Mode == CU_UNLOCK_FACTORY) {
    Bc250Report (BC250_STAGE_FACTORY, EFI_SUCCESS);
    return EFI_SUCCESS;
  }

  if (!Bc250TripSwitch ()) {
    return EFI_SUCCESS;
  }

"""

NO_LEARN = r"""  //
  // BC250 safe variant: factory learning never runs (the capture step froze
  // this board). The baseline is only needed for the factory restore, which
  // this variant does not perform, so the learning branches below stay dead.
  //
  (VOID)LoadBaseline (&Baseline);
  Have = 1;
"""


def once(text, old, new, what):
    count = text.count(old)
    if count != 1:
        sys.exit(f"error: {what}: expected exactly one match, found {count}")
    return text.replace(old, new)


def report_before(text, anchor, stage):
    return once(text, anchor, f"  Bc250Report ({stage}, EFI_SUCCESS);\n{anchor}", stage)


def report_after(text, anchor, stage):
    return once(text, anchor, f"{anchor}\n  Bc250Report ({stage}, EFI_SUCCESS);", stage)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    repo = Path(sys.argv[1])
    drv = repo / "BC250DXEv3SMUCuUnlockPkg" / "BC250DXEv3SMUCuUnlockDxe"
    c_path = drv / "BC250DXEv3SMUCuUnlockDxe.c"
    inf_path = drv / "BC250DXEv3SMUCuUnlockDxe.inf"
    conf_path = repo / "build.conf"

    c = c_path.read_text()
    if "Bc250TripSwitch" in c:
        sys.exit("error: this copy is already converted")

    c = once(
        c,
        "EFI_STATUS\nEFIAPI\nBC250DXEv3SMUCuUnlockEntryPoint (",
        HELPERS + "EFI_STATUS\nEFIAPI\nBC250DXEv3SMUCuUnlockEntryPoint (",
        "helpers",
    )
    c = once(c, "  Have = LoadBaseline (&Baseline);\n", NO_LEARN, "no learning")
    c = once(
        c,
        "  //\n  // A one-shot factory learn needs privileged SMU access even when the\n",
        GATE
        + "  //\n  // A one-shot factory learn needs privileged SMU access even when the\n",
        "gate",
    )
    c = report_after(
        c, "  Bc250SmuSetDma ((VOID *)(UINTN)DmaPage);", "BC250_STAGE_SMU_READY"
    )
    c = report_before(c, "  Status = InjectPayload ();", "BC250_STAGE_REGIONS_FREE")
    c = report_before(c, "  Status = InstallServiceTick ();", "BC250_STAGE_PAYLOAD_IN")
    c = report_before(c, "  MasksFromConfig (&Config, Masks);", "BC250_STAGE_TICK_IN")
    c = report_before(c, "  Status = InstallHook ();", "BC250_STAGE_STATE_WRITTEN")
    c = report_after(
        c,
        "  Bc250SmuCachePublish (CU_HOOK_ADDR, CU_HOOK_ADDR + 4U, CacheFlag, CacheMask);",
        "BC250_STAGE_DONE",
    )

    inf = inf_path.read_text()
    inf = once(inf, f"= {UP_NAME}\n", f"= {NAME}\n", "inf name")
    inf = once(inf, UP_GUID, FILE_GUID, "inf guid")
    inf = once(
        inf,
        "  gEfiVariableArchProtocolGuid AND\n",
        "  gEfiVariableArchProtocolGuid AND\n  gEfiVariableWriteArchProtocolGuid AND\n",
        "inf depex",
    )

    conf = conf_path.read_text()
    conf = once(conf, f'MODULE_NAME="{UP_NAME}"', f'MODULE_NAME="{NAME}"', "conf name")
    conf = once(conf, UP_GUID, FILE_GUID, "conf guid")

    c_path.write_text(c)
    inf_path.write_text(inf)
    conf_path.write_text(conf)
    print(f"converted: {NAME} {FILE_GUID}")


if __name__ == "__main__":
    main()
