// The one energy fact per line the engine needs to start: its power while it runs. Base load and operators are optional.
tableextension 50100 "EOPS Work Center" extends "Work Center"
{
    fields
    {
        field(50100; "EOPS Running kW"; Decimal)
        {
            Caption = 'Running kW';
            DataClassification = CustomerContent;
            MinValue = 0;
        }
        field(50101; "EOPS Base kW"; Decimal)
        {
            Caption = 'Base Load (kW)';
            DataClassification = CustomerContent;
            MinValue = 0;
        }
        field(50102; "EOPS Operators"; Decimal)
        {
            Caption = 'Operators per Running Hour';
            DataClassification = CustomerContent;
            MinValue = 0;
        }
        field(50103; "EOPS Min. Run Hours"; Integer)
        {
            Caption = 'Minimum Run Time (Hours)';
            DataClassification = CustomerContent;
            MinValue = 0;
        }
        field(50104; "EOPS Min. Rest Hours"; Integer)
        {
            Caption = 'Minimum Rest (Hours)';
            DataClassification = CustomerContent;
            MinValue = 0;
        }
    }
}
