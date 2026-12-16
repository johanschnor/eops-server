// The planner's settings for the move suggestions: where the service is, and the few facts the engine needs that
// Business Central does not hold. The API key is kept in isolated storage, not in this table.
table 50100 "EOPS Planning Setup"
{
    Caption = 'EOPS Setup';
    DataClassification = CustomerContent;

    fields
    {
        field(1; "Primary Key"; Code[10]) { Caption = 'Primary Key'; }
        field(10; "Service URL"; Text[250])
        {
            Caption = 'Service Address';
            ExtendedDatatype = URL;
        }
        field(20; Address; Text[250]) { Caption = 'Factory Address (for the Grid Tariff)'; }
        field(22; "Price Area"; Enum "EOPS Price Area") { Caption = 'Price Area'; }
        field(23; "Own Grid Tariff"; Boolean) { Caption = 'Use Own Grid Tariff'; }
        field(24; "Grid Tariff Base per kWh"; Decimal)
        {
            Caption = 'Grid Tariff Base Price per kWh (LCY)';
            DecimalPlaces = 2 : 5;
            MinValue = 0;
        }
        field(21; "Tariff Level"; Text[30])
        {
            Caption = 'Tariff Level';
            InitValue = 'B lav';
        }
        field(30; "Shift Start Hour"; Integer)
        {
            Caption = 'Shift Starts At';
            InitValue = 6;
            MinValue = 0;
            MaxValue = 23;
        }
        field(31; "Shift End Hour"; Integer)
        {
            Caption = 'Shift Ends At';
            InitValue = 22;
            MinValue = 1;
            MaxValue = 24;
        }
        field(32; "Weekend Staffed"; Boolean) { Caption = 'Staffed at Weekends'; }
        field(33; "Hourly Wage"; Decimal)
        {
            Caption = 'Hourly Wage (LCY)';
            MinValue = 0;
        }
        field(34; "Overtime Premium %"; Decimal)
        {
            Caption = 'Premium Outside the Shift (%)';
            MinValue = 0;
        }
        field(35; "Ship Hour"; Integer)
        {
            Caption = 'Goods Ship At';
            InitValue = 14;
            MinValue = 0;
            MaxValue = 23;
        }
        field(36; "Pallet Places"; Integer)
        {
            Caption = 'Pallet Places for Finished Goods';
            MinValue = 0;
        }
        field(37; "Crew per Hour"; Decimal)
        {
            Caption = 'Operators on Duty (0 = No Limit)';
            MinValue = 0;
        }
        field(40; "Price Agreement"; Enum "EOPS Price Agreement") { Caption = 'Price Agreement'; }
        field(41; "Fixed Price per kWh"; Decimal)
        {
            Caption = 'Fixed Price (LCY per kWh without Grid Tariff)';
            DecimalPlaces = 2 : 4;
            MinValue = 0;
        }
        field(50; Priority; Enum "EOPS Priority") { Caption = 'Priority'; }
        field(51; "Max Suggestions"; Integer)
        {
            Caption = 'Max. Suggestions';
            InitValue = 5;
            MinValue = 1;
            MaxValue = 20;
        }
        field(52; "Window Hours"; Integer)
        {
            Caption = 'Max. Moved (Hours)';
            InitValue = 48;
            MinValue = 1;
            MaxValue = 168;
        }
        field(55; "Fetch Daily"; Boolean)
        {
            Caption = 'Fetch Daily';

            trigger OnValidate()
            var
                DailyFetch: Codeunit "EOPS Daily Fetch";
            begin
                if "Fetch At" = 0T then
                    "Fetch At" := 134500T;
                DailyFetch.Schedule(Rec);
            end;
        }
        field(56; "Fetch At"; Time)
        {
            Caption = 'Fetch At';
            InitValue = 134500T;

            trigger OnValidate()
            var
                DailyFetch: Codeunit "EOPS Daily Fetch";
            begin
                if "Fetch Daily" then
                    DailyFetch.Schedule(Rec);
            end;
        }
        field(60; "Last Fetched"; DateTime)
        {
            Caption = 'Last Fetched';
            Editable = false;
        }
        field(61; "Last Message"; Text[2048])
        {
            Caption = 'Last Message';
            Editable = false;
        }
    }

    keys
    {
        key(PK; "Primary Key") { Clustered = true; }
    }

    procedure GetSetup()
    begin
        if not Get() then begin
            Init();
            Insert();
        end;
    end;
}
