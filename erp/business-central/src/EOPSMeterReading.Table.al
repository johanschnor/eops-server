// The factory's electricity meter, hour by hour or per quarter, imported from the grid company's or the meter's CSV.
// Sent with the move suggestions so the service learns each work center's real power. In Denmark the EOPS server can
// read the meter from Eloverblik instead.
table 50104 "EOPS Meter Reading"
{
    Caption = 'EOPS Meter Reading';
    DataClassification = CustomerContent;
    LookupPageId = "EOPS Meter Readings";
    DrillDownPageId = "EOPS Meter Readings";

    fields
    {
        field(1; "Reading Time"; DateTime) { Caption = 'Reading Time'; }
        field(10; kWh; Decimal)
        {
            Caption = 'kWh';
            DecimalPlaces = 0 : 3;
        }
    }

    keys
    {
        key(PK; "Reading Time") { Clustered = true; }
    }
}
