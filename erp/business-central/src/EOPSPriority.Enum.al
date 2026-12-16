// What a move must save first: CO2 without costing more kroner, or kroner without adding CO2.
enum 50101 "EOPS Priority"
{
    Extensible = false;
    Caption = 'Priority';

    value(0; CO2) { Caption = 'CO2 First'; }
    value(1; Price) { Caption = 'Price First'; }
}
