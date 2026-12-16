// The figures behind the EOPS box on the planner's role center: open suggestions and what they save, and what was
// accepted the last 30 days ("Since Filter" is set when the box opens).
table 50102 "EOPS Cue"
{
    Caption = 'EOPS';
    DataClassification = CustomerContent;

    fields
    {
        field(1; "Primary Key"; Code[10]) { Caption = 'Primary Key'; }
        field(10; "Open Suggestions"; Integer)
        {
            Caption = 'Open Suggestions';
            FieldClass = FlowField;
            CalcFormula = count("EOPS Move Suggestion" where(Status = const(Open), "New Order" = const(false), "Saving (kr.)" = filter(<> 0)));
            Editable = false;
        }
        field(11; "Open Saving"; Decimal)
        {
            Caption = 'Can Save (LCY)';
            FieldClass = FlowField;
            CalcFormula = sum("EOPS Move Suggestion"."Saving (kr.)" where(Status = const(Open)));
            DecimalPlaces = 0 : 0;
            Editable = false;
        }
        field(12; "Open CO2"; Decimal)
        {
            Caption = 'Can Save CO2 (kg)';
            FieldClass = FlowField;
            CalcFormula = sum("EOPS Move Suggestion"."CO2 Saving (kg)" where(Status = const(Open)));
            DecimalPlaces = 0 : 0;
            Editable = false;
        }
        field(20; "Accepted Saving"; Decimal)
        {
            Caption = 'Saved, 30 Days (LCY)';
            FieldClass = FlowField;
            CalcFormula = sum("EOPS Move Suggestion"."Saving (kr.)" where(Status = const(Accepted), "Handled At" = field("Since Filter")));
            DecimalPlaces = 0 : 0;
            Editable = false;
        }
        field(21; "Accepted CO2"; Decimal)
        {
            Caption = 'Saved CO2, 30 Days (kg)';
            FieldClass = FlowField;
            CalcFormula = sum("EOPS Move Suggestion"."CO2 Saving (kg)" where(Status = const(Accepted), "Handled At" = field("Since Filter")));
            DecimalPlaces = 0 : 0;
            Editable = false;
        }
        field(30; "Since Filter"; DateTime)
        {
            Caption = 'Since';
            FieldClass = FlowFilter;
        }
    }

    keys
    {
        key(PK; "Primary Key") { Clustered = true; }
    }
}
