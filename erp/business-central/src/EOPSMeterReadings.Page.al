page 50115 "EOPS Meter Readings"
{
    Caption = 'EOPS Meter Readings';
    PageType = List;
    SourceTable = "EOPS Meter Reading";
    UsageCategory = Lists;
    ApplicationArea = All;

    layout
    {
        area(Content)
        {
            repeater(Readings)
            {
                field("Reading Time"; Rec."Reading Time") { ToolTip = 'The start of the hour or quarter the reading covers.'; }
                field(kWh; Rec.kWh) { ToolTip = 'The energy used in that hour or quarter.'; }
            }
        }
    }

    actions
    {
        area(Processing)
        {
            action(ImportCsv)
            {
                Caption = 'Import CSV';
                Image = Import;
                ToolTip = 'Import readings from a CSV file with a time and kWh on each line, for example 2026-11-20 10:00;12,5 or 2026-11-20T09:00:00Z,12.5. Lines that are not readings, such as a header, are skipped. A time without a zone is your local time.';

                trigger OnAction()
                var
                    Count: Integer;
                begin
                    Count := ImportFromCsv();
                    Message(ImportedMsg, Count);
                end;
            }
        }
        area(Promoted)
        {
            actionref(ImportCsv_Promoted; ImportCsv) { }
        }
    }

    var
        ImportedMsg: Label '%1 readings imported.', Comment = '%1 = count';
        PickTxt: Label 'Choose the CSV file with the meter readings';

    local procedure ImportFromCsv() Count: Integer
    var
        Reading: Record "EOPS Meter Reading";
        InS: InStream;
        FileName: Text;
        Line: Text;
        Separator: Text;
        Parts: List of [Text];
        At: DateTime;
        Value: Decimal;
        Tab: Char;
    begin
        Tab := 9;
        if not UploadIntoStream(PickTxt, '', 'CSV (*.csv)|*.csv|All files (*.*)|*.*', FileName, InS) then
            exit(0);
        while not InS.EOS() do begin
            InS.ReadText(Line);
            Line := Line.Trim();
            if Line.Contains(';') then
                Separator := ';'
            else
                if Line.Contains(Format(Tab)) then
                    Separator := Format(Tab)
                else
                    Separator := ',';
            Parts := Line.Split(Separator);
            if Parts.Count() >= 2 then
                if ParseTime(DelChr(Parts.Get(1), '<>', ' "'), At) and ParseDecimal(DelChr(Parts.Get(2), '<>', ' "'), Value) then begin
                    if Reading.Get(At) then begin
                        Reading.kWh := Value;
                        Reading.Modify();
                    end else begin
                        Reading.Init();
                        Reading."Reading Time" := At;
                        Reading.kWh := Value;
                        Reading.Insert();
                    end;
                    Count += 1;
                end;
        end;
    end;

    // "2026-11-20T09:00:00Z" (with a zone) or "2026-11-20 10:00" / "2026-11-20T10:00" (local time).
    local procedure ParseTime(Value: Text; var At: DateTime): Boolean
    var
        D: Date;
        T: Time;
        DatePart: Text;
        TimePart: Text;
    begin
        if Value.EndsWith('Z') or (Value.LastIndexOf('+') > 10) then
            exit(Evaluate(At, Value, 9));
        Value := Value.Replace('T', ' ');
        if StrLen(Value) < 16 then
            exit(false);
        DatePart := CopyStr(Value, 1, 10);
        TimePart := CopyStr(Value, 12);
        if StrLen(TimePart) = 5 then
            TimePart += ':00';
        if not Evaluate(D, DatePart, 9) then
            exit(false);
        if not Evaluate(T, TimePart, 9) then
            exit(false);
        At := CreateDateTime(D, T);
        exit(true);
    end;

    local procedure ParseDecimal(Value: Text; var Result: Decimal): Boolean
    begin
        exit(Evaluate(Result, Value.Replace(',', '.'), 9));
    end;
}
