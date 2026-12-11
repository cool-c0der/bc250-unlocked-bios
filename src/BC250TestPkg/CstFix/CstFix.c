/** BC-250 C-state table fix.

    The firmware publishes one shared idle-state table ("BC25" / "CSTCOM3") whose
    \PCST method lists C1, C2 and C3. C2 and C3 use I/O ports 0x414 and 0x415, which
    this processor programs identically, so C3 is the same hardware state as C2 and
    only adds a second, slower-looking name for it. This driver replaces that table
    with "CSTCOM2" (CstTable.h, built from cstcom2.asl), which lists C1 and C2.

    The table is installed by another driver, possibly from a ReadyToBoot callback, so
    the work runs from an event that is signaled out of our own ReadyToBoot callback
    and therefore queues behind every callback already pending for that signal. It
    also runs once at load, which covers being loaded from the UEFI Shell. Every pass
    rescans the tables, so repeated passes are harmless.

    Safety switch: the one-byte variable BC250CstFixState decides whether the work runs.
      0  switched off, the driver does nothing
      1  armed (also the meaning of a missing variable)
      2  tripped: this boot started the work and the operating system has not confirmed it
      3  blocked: a boot found the switch still tripped, so the work was skipped
    An armed driver writes 2 before it touches anything, and the operating system writes 1
    back after a good boot.

    Result: the volatile variable BC250CstFixResult holds two UINT32, a stage and a status.
      1 off, 2 blocked on this boot, 3 blocked, 4 switch error, 10 tripped,
      20 scanned and nothing to replace, 30 replacing failed, 100 table replaced.

    When loaded from a file system, a log goes to \EFI\bc250test\out\cstfix.txt. **/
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
#include <Library/MemoryAllocationLib.h>
#include <Library/PrintLib.h>

#include "CstTable.h"

#define LOG_SIZE    2048
#define MAX_TABLES  128

#define STATE_OFF      0
#define STATE_ARMED    1
#define STATE_TRIPPED  2
#define STATE_BLOCKED  3
#define STATE_NAME     L"BC250CstFixState"
#define RESULT_NAME    L"BC250CstFixResult"
#define STATE_ATTRS    (EFI_VARIABLE_NON_VOLATILE | EFI_VARIABLE_BOOTSERVICE_ACCESS | EFI_VARIABLE_RUNTIME_ACCESS)
#define RESULT_ATTRS   (EFI_VARIABLE_BOOTSERVICE_ACCESS | EFI_VARIABLE_RUNTIME_ACCESS)

#define STAGE_SWITCH_OFF    1U
#define STAGE_BLOCKED_NOW   2U
#define STAGE_BLOCKED       3U
#define STAGE_SWITCH_ERROR  4U
#define STAGE_TRIPPED       10U
#define STAGE_NOTHING       20U
#define STAGE_FAILED        30U
#define STAGE_REPLACED      100U

STATIC EFI_GUID  mStateGuid = {
  0x5e0c7b1a, 0x93d4, 0x4c2e, { 0xa6, 0xf8, 0x1d, 0x7b, 0x42, 0xc9, 0xe3, 0x50 }
};

STATIC CONST CHAR8  mOldId[7] = { 'C', 'S', 'T', 'C', 'O', 'M', '3' };
STATIC CONST CHAR8  mNewId[7] = { 'C', 'S', 'T', 'C', 'O', 'M', '2' };

STATIC CHAR8       mLog[LOG_SIZE];
STATIC UINTN       mLogLen;
STATIC UINTN       mPass;
STATIC BOOLEAN     mReplaced;
STATIC BOOLEAN     mFailed;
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
  IN EFI_STATUS  Status
  )
{
  UINT32  Record[2];

  Record[0] = Stage;
  Record[1] = (UINT32)(Status & 0xFFFFU) | (EFI_ERROR (Status) ? 0x80000000U : 0U);
  gRT->SetVariable (RESULT_NAME, &mStateGuid, RESULT_ATTRS, sizeof (Record), Record);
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

/** TRUE when the 8-byte table id is the 7 given characters plus a NUL or space pad. **/
STATIC
BOOLEAN
IdIs (
  IN CONST CHAR8  *TableId,
  IN CONST CHAR8  *Want
  )
{
  return (CompareMem (TableId, Want, 7) == 0) && ((TableId[7] == 0) || (TableId[7] == ' '));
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
  UINTN                    OldKey;
  UINTN                    OldSize;
  VOID                     *OldCopy;
  BOOLEAN                  NewFound;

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

  OldCopy  = NULL;
  OldKey   = 0;
  OldSize  = 0;
  NewFound = FALSE;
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
    if (IdIs (Table->OemTableId, mNewId)) {
      NewFound = TRUE;
      continue;
    }
    if (!IdIs (Table->OemTableId, mOldId) || (OldCopy != NULL)) {
      continue;
    }
    if (!HasNameSeg (
           (CONST UINT8 *)Table + sizeof (EFI_ACPI_SDT_HEADER),
           Table->Length - sizeof (EFI_ACPI_SDT_HEADER),
           "PCST"
           ))
    {
      Log ("pass %u: \"CSTCOM3\" at index %u has no PCST method, kept\n", mPass, Index);
      continue;
    }
    OldSize = Table->Length;
    OldCopy = AllocateCopyPool (OldSize, Table);
    OldKey  = Key;
  }
  Log ("pass %u: %u tables scanned, old=%u new=%u\n", mPass, Index, OldCopy != NULL, NewFound);

  if (OldCopy == NULL) {
    return;
  }
  if (NewFound) {
    //
    // Both tables define \PCST. That state was never created by this driver, so
    // it is left alone rather than guessed at.
    //
    Log ("pass %u: both tables are present, nothing changed\n", mPass);
    FreePool (OldCopy);
    return;
  }

  Status = AcpiTable->UninstallAcpiTable (AcpiTable, OldKey);
  Log ("pass %u: uninstall \"CSTCOM3\" (key 0x%lx): %r\n", mPass, (UINT64)OldKey, Status);
  if (EFI_ERROR (Status)) {
    mFailed = TRUE;
    FreePool (OldCopy);
    return;
  }

  Status = AcpiTable->InstallAcpiTable (AcpiTable, mCstTable, sizeof (mCstTable), &Key);
  Log ("pass %u: install \"CSTCOM2\" (%u bytes): %r\n", mPass, sizeof (mCstTable), Status);
  if (EFI_ERROR (Status)) {
    //
    // Never leave the processors without \PCST: put the original table back.
    //
    mFailed = TRUE;
    Status  = AcpiTable->InstallAcpiTable (AcpiTable, OldCopy, OldSize, &Key);
    Log ("pass %u: original table restored: %r\n", mPass, Status);
  } else {
    mReplaced = TRUE;
  }
  FreePool (OldCopy);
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
  STATIC CONST CHAR16              Path[] = L"\\EFI\\bc250test\\out\\cstfix.txt";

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

  State  = STATE_ARMED;
  Size   = sizeof (State);
  Status = gRT->GetVariable (STATE_NAME, &mStateGuid, NULL, &Size, &State);
  if (Status == EFI_NOT_FOUND) {
    State = STATE_ARMED;
  } else if (EFI_ERROR (Status) || (Size != sizeof (State))) {
    Log ("switch: unreadable (%r), fix skipped\n", Status);
    Report (STAGE_SWITCH_ERROR, Status);
    return FALSE;
  }
  if (State == STATE_OFF) {
    Log ("switch: off, fix skipped\n");
    Report (STAGE_SWITCH_OFF, EFI_SUCCESS);
    return FALSE;
  }
  if (State == STATE_TRIPPED) {
    State  = STATE_BLOCKED;
    Status = gRT->SetVariable (STATE_NAME, &mStateGuid, STATE_ATTRS, sizeof (State), &State);
    Log ("switch: the last boot was never confirmed, now blocked (%r), fix skipped\n", Status);
    Report (STAGE_BLOCKED_NOW, Status);
    return FALSE;
  }
  if (State != STATE_ARMED) {
    Log ("switch: blocked (state %u), fix skipped\n", State);
    Report (STAGE_BLOCKED, EFI_SUCCESS);
    return FALSE;
  }
  State  = STATE_TRIPPED;
  Status = gRT->SetVariable (STATE_NAME, &mStateGuid, STATE_ATTRS, sizeof (State), &State);
  if (EFI_ERROR (Status)) {
    Log ("switch: cannot be tripped (%r), fix skipped\n", Status);
    Report (STAGE_SWITCH_ERROR, Status);
    return FALSE;
  }
  Log ("switch: armed, tripped for this boot\n");
  Report (STAGE_TRIPPED, EFI_SUCCESS);
  return TRUE;
}

STATIC
VOID
RunPass (
  VOID
  )
{
  ApplyFix ();
  if (mReplaced) {
    Report (STAGE_REPLACED, EFI_SUCCESS);
  } else if (mFailed) {
    Report (STAGE_FAILED, EFI_DEVICE_ERROR);
  } else {
    Report (STAGE_NOTHING, EFI_SUCCESS);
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
  RunPass ();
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
CstFixEntry (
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
  mImageHandle = ImageHandle;
  Log ("bc250-cstfix loaded\n");
  if (!TripSwitch ()) {
    gBS->CloseEvent (ReadyToBootEvent);
    gBS->CloseEvent (mLateEvent);
    WriteLog (ImageHandle);
    return EFI_SUCCESS;
  }
  gBS->SignalEvent (mLateEvent);
  return EFI_SUCCESS;
}
