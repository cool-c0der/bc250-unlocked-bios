/** BC-250 ACPI fix.

    1. Removes the idle-state SSDT that AmdAcpiDxe publishes ("AMD CPU"). It targets
       \_PR.C000..C00F, which this firmware never declares (processors are P000..P00F),
       so every OS logs 16 unresolved-symbol errors while loading it.
    2. Publishes no-op \APTS, \AWAK and \AFN7 methods, which the DSDT calls but no
       table defines.

    AmdAcpiDxe installs its tables from a ReadyToBoot callback, so the work runs from
    an event that is signaled out of our own ReadyToBoot callback and therefore queues
    behind every callback already pending for that signal. The same work also runs
    once at load, which covers being loaded from the UEFI Shell after ReadyToBoot.
    Every pass rescans the tables, so repeated passes are harmless.

    Safety switch: the one-byte variable BC250AcpiFixState decides whether the work runs.
      0  switched off, the driver does nothing
      1  armed (also the meaning of a missing variable)
      2  tripped: this boot started the work and the operating system has not confirmed it
      3  blocked: a boot found the switch still tripped, so the work was skipped
    An armed driver writes 2 before it touches anything, and the operating system writes 1
    back after a good boot. If the work ever stops the board from booting, the next power
    cycle finds 2, writes 3 and skips the work, and it stays skipped until someone arms the
    switch again by hand. A bad build therefore cannot lock the board out.

    When loaded from a file system, a log of every pass goes to \EFI\bc250test\out\acpifix.txt. **/
#include <Uefi.h>
#include <IndustryStandard/Acpi.h>
#include <Protocol/AcpiTable.h>
#include <Protocol/AcpiSystemDescriptionTable.h>
#include <Protocol/LoadedImage.h>
#include <Protocol/SimpleFileSystem.h>
#include <Guid/EventGroup.h>
#include <Library/UefiBootServicesTableLib.h>
#include <Library/UefiRuntimeServicesTableLib.h>
#include <Library/UefiLib.h>
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>
#include <Library/PrintLib.h>

#define LOG_SIZE   2048
#define MAX_TABLES 128

#define STATE_OFF      0
#define STATE_ARMED    1
#define STATE_TRIPPED  2
#define STATE_BLOCKED  3
#define STATE_NAME     L"BC250AcpiFixState"
#define STATE_ATTRS    (EFI_VARIABLE_NON_VOLATILE | EFI_VARIABLE_BOOTSERVICE_ACCESS | EFI_VARIABLE_RUNTIME_ACCESS)

STATIC EFI_GUID  mStateGuid = {
  0x5e0c7b1a, 0x93d4, 0x4c2e, { 0xa6, 0xf8, 0x1d, 0x7b, 0x42, 0xc9, 0xe3, 0x50 }
};

#pragma pack(1)
typedef struct {
  EFI_ACPI_DESCRIPTION_HEADER  Header;
  UINT8                        Aml[24];
} STUBS_TABLE;
#pragma pack()

STATIC CONST CHAR8  mBrokenId[8] = { 'A', 'M', 'D', ' ', 'C', 'P', 'U', 0 };
STATIC CONST CHAR8  mStubsId[8]  = { 'S', 'T', 'U', 'B', 'S', 0, 0, 0 };

STATIC STUBS_TABLE  mStubs = {
  {
    EFI_ACPI_2_0_SECONDARY_SYSTEM_DESCRIPTION_TABLE_SIGNATURE,
    sizeof (STUBS_TABLE),
    2,
    0,
    { 'B', 'C', '2', '5', '0', ' ' },
    SIGNATURE_64 ('S', 'T', 'U', 'B', 'S', 0, 0, 0),
    1,
    SIGNATURE_32 ('B', 'C', 'F', 'X'),
    1
  },
  {
    0x14, 0x07, '\\', 'A', 'P', 'T', 'S', 0x01,   // Method (\APTS, 1) {}
    0x14, 0x07, '\\', 'A', 'W', 'A', 'K', 0x01,   // Method (\AWAK, 1) {}
    0x14, 0x07, '\\', 'A', 'F', 'N', '7', 0x01    // Method (\AFN7, 1) {}
  }
};

STATIC CHAR8      mLog[LOG_SIZE];
STATIC UINTN      mLogLen;
STATIC UINTN      mPass;
STATIC EFI_EVENT  mLateEvent;
STATIC EFI_HANDLE mImageHandle;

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
BOOLEAN
HasNameSeg (
  IN CONST UINT8  *Aml,
  IN UINTN        Size,
  IN CONST CHAR8  *Seg
  )
{
  UINTN  Index;

  if (Size < 4) {
    return FALSE;
  }
  for (Index = 0; Index <= Size - 4; Index++) {
    if (CompareMem (Aml + Index, Seg, 4) == 0) {
      return TRUE;
    }
  }
  return FALSE;
}

STATIC
VOID
ApplyFix (
  VOID
  )
{
  EFI_STATUS               Status;
  EFI_ACPI_SDT_PROTOCOL    *Sdt;
  EFI_ACPI_TABLE_PROTOCOL  *AcpiTable;
  EFI_ACPI_SDT_HEADER      *Table;
  EFI_ACPI_TABLE_VERSION   Version;
  UINTN                    Key;
  UINTN                    Index;
  UINTN                    BrokenKey;
  BOOLEAN                  BrokenFound;
  BOOLEAN                  StubsFound;
  CONST UINT8              *Aml;
  UINTN                    AmlSize;

  mPass++;
  Status = gBS->LocateProtocol (&gEfiAcpiSdtProtocolGuid, NULL, (VOID **)&Sdt);
  if (EFI_ERROR (Status)) {
    Log ("pass %u: ACPI SDT protocol: %r\n", mPass, Status);
    return;
  }
  Status = gBS->LocateProtocol (&gEfiAcpiTableProtocolGuid, NULL, (VOID **)&AcpiTable);
  if (EFI_ERROR (Status)) {
    Log ("pass %u: ACPI table protocol: %r\n", mPass, Status);
    return;
  }

  BrokenFound = FALSE;
  StubsFound  = FALSE;
  BrokenKey   = 0;
  for (Index = 0; Index < MAX_TABLES; Index++) {
    Status = Sdt->GetAcpiTable (Index, &Table, &Version, &Key);
    if (EFI_ERROR (Status)) {
      break;
    }
    if ((Table->Signature != EFI_ACPI_2_0_SECONDARY_SYSTEM_DESCRIPTION_TABLE_SIGNATURE) ||
        (Table->Length <= sizeof (EFI_ACPI_SDT_HEADER)))
    {
      continue;
    }
    if (CompareMem (Table->OemTableId, mStubsId, 8) == 0) {
      StubsFound = TRUE;
      continue;
    }
    if (CompareMem (Table->OemTableId, mBrokenId, 8) != 0) {
      continue;
    }
    Aml     = (CONST UINT8 *)Table + sizeof (EFI_ACPI_SDT_HEADER);
    AmlSize = Table->Length - sizeof (EFI_ACPI_SDT_HEADER);
    if (HasNameSeg (Aml, AmlSize, "C000") && !HasNameSeg (Aml, AmlSize, "P000")) {
      BrokenFound = TRUE;
      BrokenKey   = Key;
    } else {
      Log ("pass %u: \"AMD CPU\" table at index %u does not match the broken layout, kept\n", mPass, Index);
    }
  }
  Log ("pass %u: %u tables scanned, broken=%u stubs=%u\n", mPass, Index, BrokenFound, StubsFound);

  if (BrokenFound) {
    Status = AcpiTable->UninstallAcpiTable (AcpiTable, BrokenKey);
    Log ("pass %u: uninstall \"AMD CPU\" (key 0x%lx): %r\n", mPass, (UINT64)BrokenKey, Status);
  }
  if (!StubsFound) {
    mStubs.Header.Checksum = 0;
    mStubs.Header.Checksum = CalculateCheckSum8 ((CONST UINT8 *)&mStubs, sizeof (mStubs));
    Status = AcpiTable->InstallAcpiTable (AcpiTable, &mStubs, sizeof (mStubs), &Key);
    Log ("pass %u: install STUBS: %r\n", mPass, Status);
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
  STATIC CONST CHAR16              Path[] = L"\\EFI\\bc250test\\out\\acpifix.txt";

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
  Status = Root->Open (Root, &File, (CHAR16 *)Path,
                  EFI_FILE_MODE_READ | EFI_FILE_MODE_WRITE | EFI_FILE_MODE_CREATE, 0);
  if (!EFI_ERROR (Status)) {
    Size = mLogLen;
    File->Write (File, &Size, mLog);
    File->Close (File);
  }
  Root->Close (Root);
}

/** Decide whether the work may run on this boot, and trip the switch if it may. **/
STATIC
BOOLEAN
TripSwitch (
  VOID
  )
{
  EFI_STATUS  Status;
  UINT8       State;
  UINTN       Size;

  Size   = sizeof (State);
  Status = gRT->GetVariable (STATE_NAME, &mStateGuid, NULL, &Size, &State);
  if (Status == EFI_NOT_FOUND) {
    State = STATE_ARMED;
  } else if (EFI_ERROR (Status) || (Size != sizeof (State))) {
    Log ("switch: unreadable (%r), fix skipped\n", Status);
    return FALSE;
  }
  if (State == STATE_OFF) {
    Log ("switch: off, fix skipped\n");
    return FALSE;
  }
  if (State == STATE_TRIPPED) {
    State  = STATE_BLOCKED;
    Status = gRT->SetVariable (STATE_NAME, &mStateGuid, STATE_ATTRS, sizeof (State), &State);
    Log ("switch: the last boot was never confirmed, now blocked (%r), fix skipped\n", Status);
    return FALSE;
  }
  if (State != STATE_ARMED) {
    Log ("switch: blocked (state %u), fix skipped\n", State);
    return FALSE;
  }
  State  = STATE_TRIPPED;
  Status = gRT->SetVariable (STATE_NAME, &mStateGuid, STATE_ATTRS, sizeof (State), &State);
  if (EFI_ERROR (Status)) {
    Log ("switch: cannot be tripped (%r), fix skipped\n", Status);
    return FALSE;
  }
  Log ("switch: armed, tripped for this boot\n");
  return TRUE;
}

STATIC
VOID
EFIAPI
LateNotify (
  IN EFI_EVENT  Event,
  IN VOID       *Context
  )
{
  ApplyFix ();
  WriteLog (mImageHandle);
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
AcpiFixEntry (
  IN EFI_HANDLE        ImageHandle,
  IN EFI_SYSTEM_TABLE  *SystemTable
  )
{
  EFI_STATUS  Status;
  EFI_EVENT   ReadyToBootEvent;

  Status = gBS->CreateEvent (EVT_NOTIFY_SIGNAL, TPL_CALLBACK, LateNotify, NULL, &mLateEvent);
  if (EFI_ERROR (Status)) {
    return Status;
  }
  Status = gBS->CreateEventEx (EVT_NOTIFY_SIGNAL, TPL_CALLBACK, ReadyToBootNotify, NULL,
                  &gEfiEventReadyToBootGuid, &ReadyToBootEvent);
  if (EFI_ERROR (Status)) {
    gBS->CloseEvent (mLateEvent);
    return Status;
  }
  mImageHandle = ImageHandle;
  Log ("bc250-acpifix loaded\n");
  if (!TripSwitch ()) {
    gBS->CloseEvent (ReadyToBootEvent);
    gBS->CloseEvent (mLateEvent);
    WriteLog (ImageHandle);
    return EFI_SUCCESS;
  }
  gBS->SignalEvent (mLateEvent);
  return EFI_SUCCESS;
}
