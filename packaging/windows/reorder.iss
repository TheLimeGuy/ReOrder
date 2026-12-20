#ifndef AppVersion
  #define AppVersion "0.0.0-main"
#endif
#ifndef AppNumericVersion
  #define AppNumericVersion "0.0.0.0"
#endif
#ifndef OutputBaseFilename
  #define OutputBaseFilename "ReOrder-Setup-main-win-x64"
#endif
#ifndef SourceDir
  #define SourceDir "..\..\dist\ReOrder"
#endif
#ifndef OutputDir
  #define OutputDir "..\..\dist\installer"
#endif

[Setup]
AppId={{8D6B4F9E-4C2A-4B1D-9F3E-7A2C1B5D8E90}
AppName=ReOrder — Stock Replenishment
AppVersion={#AppVersion}
AppVerName=ReOrder — Stock Replenishment {#AppVersion}
AppPublisher=TheLimeGuy
AppPublisherURL=https://github.com/TheLimeGuy/ReOrder
AppSupportURL=https://github.com/TheLimeGuy/ReOrder/issues
AppUpdatesURL=https://github.com/TheLimeGuy/ReOrder/releases
DefaultDirName={localappdata}\Programs\ReOrder
DefaultGroupName=ReOrder
DisableProgramGroupPage=yes
LicenseFile=..\..\LICENSE
OutputDir={#OutputDir}
OutputBaseFilename={#OutputBaseFilename}
SetupIconFile=..\assets\reorder.ico
WizardImageFile=..\assets\wizard-side.bmp
WizardSmallImageFile=..\assets\wizard-small.bmp
UninstallDisplayIcon={app}\ReOrder.exe
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
AppMutex=ReOrder_SingleInstance
CloseApplications=yes
CloseApplicationsFilter=ReOrder.exe
RestartApplications=no
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
VersionInfoVersion={#AppNumericVersion}
VersionInfoTextVersion={#AppVersion}
VersionInfoCompany=TheLimeGuy
VersionInfoDescription=ReOrder — Stock Replenishment Desktop Installer
VersionInfoProductName=ReOrder — Stock Replenishment
VersionInfoProductVersion={#AppNumericVersion}
VersionInfoCopyright=Copyright (c) TheLimeGuy (MIT License)

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\ReOrder — Stock Replenishment"; Filename: "{app}\ReOrder.exe"; IconFilename: "{app}\ReOrder.exe"
Name: "{autodesktop}\ReOrder — Stock Replenishment"; Filename: "{app}\ReOrder.exe"; IconFilename: "{app}\ReOrder.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\ReOrder.exe"; Description: "{cm:LaunchProgram,ReOrder — Stock Replenishment}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if (CurUninstallStep = usPostUninstall) and (not UninstallSilent()) then
  begin
    DataDir := ExpandConstant('{localappdata}\ReOrder\data');
    if DirExists(DataDir) then
    begin
      if MsgBox(
        'Do you also want to remove your saved ReOrder data directory?' + #13#10 + #13#10 +
        DataDir + #13#10 + #13#10 +
        'Choose No to preserve your database, supplier feeds, documents, and overrides.',
        mbConfirmation,
        MB_YESNO or MB_DEFBUTTON2
      ) = IDYES then
      begin
        DelTree(DataDir, True, True, True);
      end;
    end;
  end;
end;
