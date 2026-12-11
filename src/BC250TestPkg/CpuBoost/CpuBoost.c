/** BC-250 boot-time CPU overclock.

    The processor's system management unit (SMU) limits how fast the cores may run
    under load. Stock is about 3500 MHz. This driver raises that limit once per boot
    with the SMU's own "set maximum boost frequency" message (queue 3, message 0x8F,
    argument in MHz). The SMU chooses the matching voltage by itself. Nothing is
    stored in the SMU: a boot without this driver is stock again.

    Frequency: the UINT32 variable BC250CpuBoostMhz. Missing means DEFAULT_MHZ,
    0 means "leave the processor stock", anything else must lie within
    MIN_MHZ..MAX_MHZ or the driver does nothing.

    The message is sent when the firmware is about to start the operating system
    (ReadyToBoot), behind every callback already queued for that signal, so the
    firmware's own setup runs at stock speed. Loaded from the UEFI Shell, where that
    signal has already passed, it is sent at load.

    Safety switch: the one-byte variable BC250CpuBoostState decides whether the work runs.
      0  switched off, the driver does nothing
      1  armed (also the meaning of a missing variable)
      2  tripped: this boot raised the limit and the operating system has not confirmed it
      3  blocked: a boot found the switch still tripped, so the limit was left stock
    An armed driver writes 2 before it talks to the SMU, and the operating system writes 1
    back after a good boot. A boot that hangs or resets with the overclock active is
    therefore followed by a stock boot.

    Result: the volatile variable BC250CpuBoostResult holds three UINT32: a stage, a
    status and the frequency in MHz.
      1 off, 2 blocked on this boot, 3 blocked, 4 switch error, 5 frequency set to 0,
      6 frequency out of range, 7 not a BC-250, 10 tripped, 30 SMU not ready,
      31 SMU did not answer, 32 SMU refused, 100 limit raised.

    When loaded from a file system, a log goes to \EFI\bc250test\out\cpuboost.txt. **/
#include <Uefi.h>
#include <Protocol/LoadedImage.h>
#include <Protocol/SimpleFileSystem.h>
#include <Guid/EventGroup.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Library/UefiRuntimeServicesTableLib.h>
#include <Library/UefiLib.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/IoLib.h>
#include <Library/PrintLib.h>

#define LOG_SIZE  2048

#define DEFAULT_MHZ  3700U
#define MIN_MHZ      3500U
#define MAX_MHZ      3800U

#define STATE_OFF      0
#define STATE_ARMED    1
#define STATE_TRIPPED  2
#define STATE_BLOCKED  3
#define STATE_NAME     L"BC250CpuBoostState"
#define RESULT_NAME    L"BC250CpuBoostResult"
#define MHZ_NAME       L"BC250CpuBoostMhz"
#define STATE_ATTRS    (EFI_VARIABLE_NON_VOLATILE | EFI_VARIABLE_BOOTSERVICE_ACCESS | EFI_VARIABLE_RUNTIME_ACCESS)
#define RESULT_ATTRS   (EFI_VARIABLE_BOOTSERVICE_ACCESS | EFI_VARIABLE_RUNTIME_ACCESS)

#define STAGE_SWITCH_OFF    1U
#define STAGE_BLOCKED_NOW   2U
#define STAGE_BLOCKED       3U
#define STAGE_SWITCH_ERROR  4U
#define STAGE_VALUE_OFF     5U
#define STAGE_VALUE_BAD     6U
#define STAGE_WRONG_BOARD   7U
#define STAGE_TRIPPED       10U
#define STAGE_SMU_BUSY      30U
#define STAGE_SMU_SILENT    31U
#define STAGE_SMU_REFUSED   32U
#define STAGE_APPLIED       100U

//
// The SMU is reached through an index/data register pair in the configuration
// space of the host bridge (bus 0, device 0, function 0).
//
#define PCI_CONFIG_ADDRESS  0xCF8
#define PCI_CONFIG_DATA     0xCFC
#define HOST_BRIDGE         0x80000000U
#define HOST_BRIDGE_ID      0x13E01022U
#define SMU_INDEX_REG       0xB8U
#define SMU_DATA_REG        0xBCU

#define SMU_Q3_MESSAGE   0x03B10A20U
#define SMU_Q3_RESPONSE  0x03B10A80U
#define SMU_Q3_ARGUMENT  0x03B10A88U
#define SMU_OK           1U
#define SMU_SET_BOOST_LIMIT  0x8FU

#define SMU_POLL_US        100U
#define SMU_READY_POLLS    1000U   // 100 ms for an earlier message to finish
#define SMU_ANSWER_POLLS   5000U   // 500 ms for the answer to ours

STATIC EFI_GUID  mStateGuid = {
  0x5e0c7b1a, 0x93d4, 0x4c2e, { 0xa6, 0xf8, 0x1d, 0x7b, 0x42, 0xc9, 0xe3, 0x50 }
};

STATIC CHAR8       mLog[LOG_SIZE];
STATIC UINTN       mLogLen;
STATIC BOOLEAN     mDone;
STATIC EFI_EVENT   mLateEvent;
STATIC EFI_HANDLE  mImageHandle;

STATIC
VOID
EFIAPI
Log (
  IN CONST CHAR8  *Fmt,
  ...
  )
{
  VA_LIST  Args;

  if (mLogLen >= LOG_SIZE - 1) {
    return;
  }
  VA_START (Args, Fmt);
  mLogLen += AsciiVSPrint (mLog + mLogLen, LOG_SIZE - mLogLen, Fmt, Args);
  VA_END (Args);
}

STATIC
VOID
Report (
  IN UINT32      Stage,
  IN EFI_STATUS  Status,
  IN UINT32      Mhz
  )
{
  UINT32  Record[3];

  Record[0] = Stage;
  Record[1] = (UINT32)(Status & 0xFFFFU) | (EFI_ERROR (Status) ? 0x80000000U : 0U);
  Record[2] = Mhz;
  gRT->SetVariable (RESULT_NAME, &mStateGuid, RESULT_ATTRS, sizeof (Record), Record);
}

STATIC
UINT32
HostBridgeRead (
  IN UINT32  Register
  )
{
  UINT32  Saved;
  UINT32  Value;

  Saved = IoRead32 (PCI_CONFIG_ADDRESS);
  IoWrite32 (PCI_CONFIG_ADDRESS, HOST_BRIDGE | Register);
  Value = IoRead32 (PCI_CONFIG_DATA);
  IoWrite32 (PCI_CONFIG_ADDRESS, Saved);
  return Value;
}

STATIC
VOID
HostBridgeWrite (
  IN UINT32  Register,
  IN UINT32  Value
  )
{
  UINT32  Saved;

  Saved = IoRead32 (PCI_CONFIG_ADDRESS);
  IoWrite32 (PCI_CONFIG_ADDRESS, HOST_BRIDGE | Register);
  IoWrite32 (PCI_CONFIG_DATA, Value);
  IoWrite32 (PCI_CONFIG_ADDRESS, Saved);
}

STATIC
UINT32
SmuRead (
  IN UINT32  Address
  )
{
  HostBridgeWrite (SMU_INDEX_REG, Address);
  return HostBridgeRead (SMU_DATA_REG);
}

STATIC
VOID
SmuWrite (
  IN UINT32  Address,
  IN UINT32  Value
  )
{
  HostBridgeWrite (SMU_INDEX_REG, Address);
  HostBridgeWrite (SMU_DATA_REG, Value);
}

/** Wait until the response register is non-zero. Returns its value, 0 on timeout. **/
STATIC
UINT32
SmuWaitResponse (
  IN UINTN  Polls
  )
{
  UINT32  Response;

  while (TRUE) {
    Response = SmuRead (SMU_Q3_RESPONSE);
    if ((Response != 0) || (Polls == 0)) {
      return Response;
    }
    Polls--;
    gBS->Stall (SMU_POLL_US);
  }
}

/** Send the boost limit to the SMU and report what happened. The whole exchange runs
    with interrupts off, so no timer callback of another driver can use the shared
    index/data registers or the message queue in the middle of it. **/
STATIC
VOID
SendLimit (
  IN UINT32  Mhz
  )
{
  EFI_TPL  OldTpl;
  UINT32   Before;
  UINT32   Response;
  UINT32   Returned;

  OldTpl = gBS->RaiseTPL (TPL_HIGH_LEVEL);
  Before = SmuWaitResponse (SMU_READY_POLLS);
  if (Before == 0) {
    gBS->RestoreTPL (OldTpl);
    Log ("smu: an earlier message never finished, nothing sent\n");
    Report (STAGE_SMU_BUSY, EFI_TIMEOUT, Mhz);
    return;
  }
  SmuWrite (SMU_Q3_RESPONSE, 0);
  SmuWrite (SMU_Q3_ARGUMENT, Mhz);
  SmuWrite (SMU_Q3_ARGUMENT + 4, 0);
  SmuWrite (SMU_Q3_MESSAGE, SMU_SET_BOOST_LIMIT);
  Response = SmuWaitResponse (SMU_ANSWER_POLLS);
  Returned = SmuRead (SMU_Q3_ARGUMENT);
  gBS->RestoreTPL (OldTpl);

  Log ("smu: boost limit %u MHz -> response 0x%x, returned %u\n", Mhz, Response, Returned);
  if (Response == 0) {
    Report (STAGE_SMU_SILENT, EFI_TIMEOUT, Mhz);
  } else if (Response != SMU_OK) {
    Report (STAGE_SMU_REFUSED, EFI_DEVICE_ERROR, Mhz);
  } else {
    Report (STAGE_APPLIED, EFI_SUCCESS, Mhz);
  }
}

STATIC
VOID
WriteLog (
  IN EFI_HANDLE  ImageHandle
  )
{
  EFI_STATUS                       Status;
  EFI_LOADED_IMAGE_PROTOCOL        *Li;
  EFI_SIMPLE_FILE_SYSTEM_PROTOCOL  *Fs;
  EFI_FILE_PROTOCOL                *Root;
  EFI_FILE_PROTOCOL                *File;
  UINTN                            Size;
  STATIC CONST CHAR16              Path[] = L"\\EFI\\bc250test\\out\\cpuboost.txt";

  Status = gBS->HandleProtocol (ImageHandle, &gEfiLoadedImageProtocolGuid, (VOID **)&Li);
  if (EFI_ERROR (Status) || (Li->DeviceHandle == NULL)) {
    return;
  }
  Status = gBS->HandleProtocol (Li->DeviceHandle, &gEfiSimpleFileSystemProtocolGuid, (VOID **)&Fs);
  if (EFI_ERROR (Status)) {
    return;
  }
  if (EFI_ERROR (Fs->OpenVolume (Fs, &Root))) {
    return;
  }
  Status = Root->Open (Root, &File, (CHAR16 *)Path, EFI_FILE_MODE_READ | EFI_FILE_MODE_WRITE, 0);
  if (!EFI_ERROR (Status)) {
    File->Delete (File);
  }
  Status = Root->Open (
                   Root,
                   &File,
                   (CHAR16 *)Path,
                   EFI_FILE_MODE_READ | EFI_FILE_MODE_WRITE | EFI_FILE_MODE_CREATE,
                   0
                   );
  if (!EFI_ERROR (Status)) {
    Size = mLogLen;
    File->Write (File, &Size, mLog);
    File->Close (File);
  }
  Root->Close (Root);
}

/** TRUE when this image was loaded from a file system (the UEFI Shell), not from flash. **/
STATIC
BOOLEAN
LoadedFromDisk (
  IN EFI_HANDLE  ImageHandle
  )
{
  EFI_STATUS                       Status;
  EFI_LOADED_IMAGE_PROTOCOL        *Li;
  EFI_SIMPLE_FILE_SYSTEM_PROTOCOL  *Fs;

  Status = gBS->HandleProtocol (ImageHandle, &gEfiLoadedImageProtocolGuid, (VOID **)&Li);
  if (EFI_ERROR (Status) || (Li->DeviceHandle == NULL)) {
    return FALSE;
  }
  Status = gBS->HandleProtocol (Li->DeviceHandle, &gEfiSimpleFileSystemProtocolGuid, (VOID **)&Fs);
  return !EFI_ERROR (Status);
}

/** Read the wanted frequency. FALSE (with the result reported) when there is nothing to do. **/
STATIC
BOOLEAN
WantedMhz (
  OUT UINT32  *Mhz
  )
{
  EFI_STATUS  Status;
  UINT32      Value;
  UINTN       Size;

  Value  = 0;
  Size   = sizeof (Value);
  Status = gRT->GetVariable (MHZ_NAME, &mStateGuid, NULL, &Size, &Value);
  if (Status == EFI_NOT_FOUND) {
    Value = DEFAULT_MHZ;
    Log ("frequency: no variable, built-in %u MHz\n", Value);
  } else if (EFI_ERROR (Status) || (Size != sizeof (Value))) {
    Log ("frequency: variable unreadable (%r), processor left stock\n", Status);
    Report (STAGE_VALUE_BAD, Status, 0);
    return FALSE;
  } else {
    Log ("frequency: variable says %u MHz\n", Value);
  }
  if (Value == 0) {
    Log ("frequency: 0, processor left stock\n");
    Report (STAGE_VALUE_OFF, EFI_SUCCESS, 0);
    return FALSE;
  }
  if ((Value < MIN_MHZ) || (Value > MAX_MHZ)) {
    Log ("frequency: outside %u..%u MHz, processor left stock\n", MIN_MHZ, MAX_MHZ);
    Report (STAGE_VALUE_BAD, EFI_INVALID_PARAMETER, Value);
    return FALSE;
  }
  *Mhz = Value;
  return TRUE;
}

/** Decide whether the work may run on this boot, and trip the switch if it may. **/
STATIC
BOOLEAN
TripSwitch (
  IN UINT32  Mhz
  )
{
  EFI_STATUS  Status;
  UINT8       State;
  UINTN       Size;

  State  = STATE_ARMED;
  Size   = sizeof (State);
  Status = gRT->GetVariable (STATE_NAME, &mStateGuid, NULL, &Size, &State);
  if (Status == EFI_NOT_FOUND) {
    State = STATE_ARMED;
  } else if (EFI_ERROR (Status) || (Size != sizeof (State))) {
    Log ("switch: unreadable (%r), processor left stock\n", Status);
    Report (STAGE_SWITCH_ERROR, Status, Mhz);
    return FALSE;
  }
  if (State == STATE_OFF) {
    Log ("switch: off, processor left stock\n");
    Report (STAGE_SWITCH_OFF, EFI_SUCCESS, Mhz);
    return FALSE;
  }
  if (State == STATE_TRIPPED) {
    State  = STATE_BLOCKED;
    Status = gRT->SetVariable (STATE_NAME, &mStateGuid, STATE_ATTRS, sizeof (State), &State);
    Log ("switch: the last boot was never confirmed, now blocked (%r), processor left stock\n", Status);
    Report (STAGE_BLOCKED_NOW, Status, Mhz);
    return FALSE;
  }
  if (State != STATE_ARMED) {
    Log ("switch: blocked (state %u), processor left stock\n", State);
    Report (STAGE_BLOCKED, EFI_SUCCESS, Mhz);
    return FALSE;
  }
  State  = STATE_TRIPPED;
  Status = gRT->SetVariable (STATE_NAME, &mStateGuid, STATE_ATTRS, sizeof (State), &State);
  if (EFI_ERROR (Status)) {
    Log ("switch: cannot be tripped (%r), processor left stock\n", Status);
    Report (STAGE_SWITCH_ERROR, Status, Mhz);
    return FALSE;
  }
  Log ("switch: armed, tripped for this boot\n");
  Report (STAGE_TRIPPED, EFI_SUCCESS, Mhz);
  return TRUE;
}

STATIC
VOID
RunOnce (
  VOID
  )
{
  UINT32  Mhz;
  UINT32  BridgeId;

  if (mDone) {
    return;
  }
  mDone = TRUE;

  BridgeId = HostBridgeRead (0);
  if (BridgeId != HOST_BRIDGE_ID) {
    Log ("host bridge id 0x%08x is not a BC-250, processor left stock\n", BridgeId);
    Report (STAGE_WRONG_BOARD, EFI_UNSUPPORTED, 0);
  } else if (WantedMhz (&Mhz) && TripSwitch (Mhz)) {
    SendLimit (Mhz);
  }
  WriteLog (mImageHandle);
}

STATIC
VOID
EFIAPI
LateNotify (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  RunOnce ();
}

STATIC
VOID
EFIAPI
ReadyToBootNotify (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  gBS->SignalEvent (mLateEvent);
}

EFI_STATUS
EFIAPI
CpuBoostEntry (
  IN EFI_HANDLE        ImageHandle,
  IN EFI_SYSTEM_TABLE  *SystemTable
  )
{
  EFI_STATUS  Status;
  EFI_EVENT   ReadyToBootEvent;

  mImageHandle = ImageHandle;
  Log ("bc250-cpuboost loaded\n");
  if (LoadedFromDisk (ImageHandle)) {
    RunOnce ();
    return EFI_SUCCESS;
  }

  Status = gBS->CreateEvent (EVT_NOTIFY_SIGNAL, TPL_CALLBACK, LateNotify, NULL, &mLateEvent);
  if (EFI_ERROR (Status)) {
    return Status;
  }
  Status = gBS->CreateEventEx (
                  EVT_NOTIFY_SIGNAL,
                  TPL_CALLBACK,
                  ReadyToBootNotify,
                  NULL,
                  &gEfiEventReadyToBootGuid,
                  &ReadyToBootEvent
                  );
  if (EFI_ERROR (Status)) {
    gBS->CloseEvent (mLateEvent);
    return Status;
  }
  return EFI_SUCCESS;
}
