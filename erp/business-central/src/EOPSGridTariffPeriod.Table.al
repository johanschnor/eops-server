// The company's own time-of-use grid tariff, used instead of the Danish lookup by address (outside Denmark, or to
// override it): each hour costs the base price on the setup page plus the surcharge of every period it falls in.
table 50103 "EOPS Grid Tariff Period"
{
    Caption = 'EOPS Grid Tariff Period';
    DataClassification = CustomerContent;
    LookupPageId = "EOPS Grid Tariff Periods";
    DrillDownPageId = "EOPS Grid Tariff Periods";

    fields
    {
        field(1; "Entry No."; Integer)
        {
            Caption = 'Entry No.';
            AutoIncrement = true;
        }
        field(10; "From Hour"; Integer)
        {
            Caption = 'From Hour';
            MinValue = 0;
            MaxValue = 23;
        }
        field(11; "To Hour"; Integer)
        {
            Caption = 'To Hour';
            InitValue = 24;
            MinValue = 1;
            MaxValue = 24;
        }
        field(20; "Surcharge per kWh"; Decimal)
        {
            Caption = 'Surcharge per kWh (LCY)';
            DecimalPlaces = 2 : 5;
        }
        field(30; "Weekdays Only"; Boolean) { Caption = 'Weekdays Only'; }
        field(40; "From Month"; Integer)
        {
            Caption = 'From Month';
            MinValue = 0;
            MaxValue = 12;
        }
        field(41; "To Month"; Integer)
        {
            Caption = 'To Month';
            MinValue = 0;
            MaxValue = 12;
        }
    }

    keys
    {
        key(PK; "Entry No.") { Clustered = true; }
    }
}
