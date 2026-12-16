// "BC sends, the service answers": collects the production orders, items, routings, BOMs, work centers and open sales
// and purchase lines with the same field names as the extension's API pages, posts them with the company's key to the
// EOPS service, and stores the move suggestions it returns. Accept moves a planned or firm planned production
// order to the suggested start (a swap: both orders; a split: the order keeps its share and a new order makes the rest)
// and refreshes it forward from there; released orders are never changed automatically.
codeunit 50100 "EOPS Planning Client"
{
    Permissions = tabledata "EOPS Move Suggestion" = RIMD, tabledata "EOPS Planning Setup" = RIM;

    var
        ApiKeyStorageKeyTok: Label 'EOPS-API-KEY', Locked = true;
        NoKeyErr: Label 'There is no API key. Use the key set as EOPS_API_NOEGLE on your EOPS server, and enter it on the EOPS Setup page.';
        NoUrlErr: Label 'The service address is missing on the EOPS Setup page.';
        HttpErr: Label 'The service did not answer: %1', Comment = '%1 = the error';
        ServiceErr: Label 'The service answered: %1', Comment = '%1 = the service''s message';
        ReleasedErr: Label 'Order %1 is released. Released orders are not changed automatically, because consumption or output may have been posted. Change the order''s start and end yourself.', Comment = '%1 = production order no.';
        ChangedErr: Label 'Order %1 has changed since the suggestion was fetched (the start was %2, now %3). Get new suggestions.', Comment = '%1 = order, %2 = start then, %3 = start now';
        NotOpenErr: Label 'The suggestion has already been handled.';
        ResultTxt: Label 'Moved: new start %1, new end %2.', Comment = '%1 = new start, %2 = new end';
        FetchedTxt: Label '%1 suggestions fetched. They save %2 (LCY) and %3 kg CO2 in total.', Comment = '%1 = count, %2 = amount in local currency, %3 = kg';
        SplitErr: Label 'Order %1 of %2 units cannot be split: one of the parts would be 0.', Comment = '%1 = order, %2 = quantity';
        ShortenedTxt: Label 'Shortened to %1 units, ends %2.', Comment = '%1 = quantity, %2 = end';
        CreatedTxt: Label 'New order %1: %2 units, start %3, end %4.', Comment = '%1 = order, %2 = quantity, %3 = start, %4 = end';

    procedure SetApiKey(NewKey: Text)
    begin
        if NewKey = '' then begin
            if IsolatedStorage.Contains(ApiKeyStorageKeyTok, DataScope::Company) then
                IsolatedStorage.Delete(ApiKeyStorageKeyTok, DataScope::Company);
            exit;
        end;
        if EncryptionEnabled() then
            IsolatedStorage.SetEncrypted(ApiKeyStorageKeyTok, NewKey, DataScope::Company)
        else
            IsolatedStorage.Set(ApiKeyStorageKeyTok, NewKey, DataScope::Company);
    end;

    procedure HasApiKey(): Boolean
    begin
        exit(IsolatedStorage.Contains(ApiKeyStorageKeyTok, DataScope::Company));
    end;

    local procedure GetApiKey() Value: Text
    begin
        if not IsolatedStorage.Get(ApiKeyStorageKeyTok, DataScope::Company, Value) then
            Error(NoKeyErr);
    end;

    /// <summary>Sends the company's data and replaces the open suggestions with the new ones. Returns how many.</summary>
    procedure FetchSuggestions(): Integer
    var
        Setup: Record "EOPS Planning Setup";
        Client: HttpClient;
        Request: HttpRequestMessage;
        Response: HttpResponseMessage;
        Content: HttpContent;
        ContentHeaders: HttpHeaders;
        RequestHeaders: HttpHeaders;
        Body: Text;
        ResponseText: Text;
        Answer: JsonObject;
        Count: Integer;
    begin
        Setup.GetSetup();
        if Setup."Service URL" = '' then
            Error(NoUrlErr);
        BuildPayload(Setup).WriteTo(Body);
        Content.WriteFrom(Body);
        Content.GetHeaders(ContentHeaders);
        if ContentHeaders.Contains('Content-Type') then
            ContentHeaders.Remove('Content-Type');
        ContentHeaders.Add('Content-Type', 'application/json');
        Request.Method := 'POST';
        Request.SetRequestUri(Setup."Service URL".TrimEnd('/') + '/api/bc/flytteforslag');
        Request.Content := Content;
        Request.GetHeaders(RequestHeaders);
        RequestHeaders.Add('Authorization', 'Bearer ' + GetApiKey());
        Client.Timeout := 180000;
        if not Client.Send(Request, Response) then
            Error(HttpErr, GetLastErrorText());
        Response.Content.ReadAs(ResponseText);
        if not Answer.ReadFrom(ResponseText) then
            Error(HttpErr, CopyStr(ResponseText, 1, 250));
        if GetText(Answer, 'status') <> 'ok' then
            Error(ServiceErr, GetText(Answer, 'besked'));
        Count := StoreSuggestions(Answer);
        Setup."Last Fetched" := CurrentDateTime();
        Setup."Last Message" := CopyStr(StrSubstNo(FetchedTxt, Count, GetDecimal(Answer, 'samlet', 'sparer_kr'), GetDecimal(Answer, 'samlet', 'sparer_co2_kg')), 1, MaxStrLen(Setup."Last Message"));
        Setup.Modify();
        exit(Count);
    end;

    local procedure StoreSuggestions(Answer: JsonObject) Count: Integer
    var
        Suggestion: Record "EOPS Move Suggestion";
        Token: JsonToken;
        Item: JsonToken;
        Changes: JsonToken;
        Change: JsonToken;
        O: JsonObject;
        Fetched: DateTime;
        First: Boolean;
    begin
        Suggestion.SetRange(Status, Suggestion.Status::Open);
        Suggestion.DeleteAll();
        Fetched := CurrentDateTime();
        if not Answer.Get('forslag', Token) then
            exit(0);
        foreach Item in Token.AsArray() do begin
            O := Item.AsObject();
            // A swap has two changes; a move one (also given at the top for older answers).
            if not O.Get('ændringer', Changes) then begin
                Clear(Changes);
                Changes.ReadFrom('[]');
                Changes.AsArray().Add(O);
            end;
            if not WasRejected(Changes.AsArray()) then begin
                First := true;
                foreach Change in Changes.AsArray() do begin
                    Suggestion.Init();
                    Suggestion."Entry No." := 0;
                    Suggestion."Suggestion No." := GetInteger(O, 'nr');
                    Suggestion."Fetched At" := Fetched;
                    Suggestion.Kind := CopyStr(GetText(O, 'type'), 1, MaxStrLen(Suggestion.Kind));
                    FillChange(Suggestion, Change.AsObject());
                    // The saving belongs to the suggestion as a whole: shown on its first row only.
                    if First then begin
                        Suggestion."Saving (kr.)" := GetDecimal(O, 'sparer_kr', '');
                        Suggestion."CO2 Saving (kg)" := GetDecimal(O, 'sparer_co2_kg', '');
                    end;
                    Suggestion.Reason := CopyStr(GetText(O, 'begrundelse'), 1, MaxStrLen(Suggestion.Reason));
                    Suggestion."Valid Alone" := GetBoolean(O, 'gyldig_alene');
                    Suggestion.Status := Suggestion.Status::Open;
                    Suggestion.Insert();
                    First := false;
                end;
                Count += 1;
            end;
        end;
    end;

    local procedure FillChange(var Suggestion: Record "EOPS Move Suggestion"; C: JsonObject)
    begin
        Suggestion."Prod. Order Status" := StatusFromName(GetText(C, 'ordre_status'));
        Suggestion."Prod. Order No." := CopyStr(GetText(C, 'produktionsordre'), 1, MaxStrLen(Suggestion."Prod. Order No."));
        Suggestion."Item No." := CopyStr(GetText(C, 'vare'), 1, MaxStrLen(Suggestion."Item No."));
        Suggestion."Item Description" := CopyStr(GetText(C, 'varenavn'), 1, MaxStrLen(Suggestion."Item Description"));
        Suggestion."Work Center No." := CopyStr(GetText(C, 'linje'), 1, MaxStrLen(Suggestion."Work Center No."));
        Suggestion."From Text" := CopyStr(GetText(C, 'fra'), 1, MaxStrLen(Suggestion."From Text"));
        Suggestion."To Text" := CopyStr(GetText(C, 'til'), 1, MaxStrLen(Suggestion."To Text"));
        Suggestion."Original Starting Date-Time" := GetDateTime(C, 'oprindelig_start');
        Suggestion."New Starting Date-Time" := GetDateTime(C, 'ny_start');
        Suggestion."New Ending Date-Time" := GetDateTime(C, 'ny_slut');
        Suggestion."Quantity Share" := GetDecimal(C, 'andel_af_antal', '');
        Suggestion."New Order" := GetBoolean(C, 'ny_ordre');
    end;

    // A suggestion with a change the planner rejected before is not suggested again.
    local procedure WasRejected(Changes: JsonArray): Boolean
    var
        Rejected: Record "EOPS Move Suggestion";
        Change: JsonToken;
    begin
        foreach Change in Changes do begin
            Rejected.SetRange("Prod. Order No.", CopyStr(GetText(Change.AsObject(), 'produktionsordre'), 1, MaxStrLen(Rejected."Prod. Order No.")));
            Rejected.SetRange("New Starting Date-Time", GetDateTime(Change.AsObject(), 'ny_start'));
            Rejected.SetRange(Status, Rejected.Status::Rejected);
            if not Rejected.IsEmpty() then
                exit(true);
        end;
        exit(false);
    end;

    /// <summary>Accepts the whole suggestion the row belongs to: every order in it is moved to its new start and refreshed
    /// forward. Only planned and firm planned orders; all are checked before any is changed.</summary>
    procedure Accept(var Suggestion: Record "EOPS Move Suggestion")
    var
        Rows: Record "EOPS Move Suggestion";
        ProdOrder: Record "Production Order";
    begin
        SameSuggestion(Suggestion, Rows);
        if Rows.FindSet() then
            repeat
                if not (Rows."Prod. Order Status" in [Rows."Prod. Order Status"::Planned, Rows."Prod. Order Status"::"Firm Planned"]) then
                    Error(ReleasedErr, Rows."Prod. Order No.");
                ProdOrder.Get(Rows."Prod. Order Status", Rows."Prod. Order No.");
                // The order must still start where it did when the suggestion was made (within the hour the engine plans in).
                if Abs(ProdOrder."Starting Date-Time" - Rows."Original Starting Date-Time") >= 3600000 then
                    Error(ChangedErr, ProdOrder."No.", Rows."Original Starting Date-Time", ProdOrder."Starting Date-Time");
            until Rows.Next() = 0;
        if Suggestion.Kind = 'del' then
            SplitOrder(Rows)
        else
            if Rows.FindSet(true) then
                repeat
                    MoveOrder(Rows);
                until Rows.Next() = 0;
        Suggestion.Get(Suggestion."Entry No.");
    end;

    // A split: the original keeps its start and its share of the quantity; a new order with the same item, status and
    // location makes the rest from the suggested start. The total quantity stays the same.
    local procedure SplitOrder(var Rows: Record "EOPS Move Suggestion")
    var
        Original: Record "EOPS Move Suggestion";
        Rest: Record "EOPS Move Suggestion";
        ProdOrder: Record "Production Order";
        NewOrder: Record "Production Order";
        FirstQty: Decimal;
        RestQty: Decimal;
    begin
        Original.CopyFilters(Rows);
        Original.SetRange("New Order", false);
        Original.FindFirst();
        Rest.CopyFilters(Rows);
        Rest.SetRange("New Order", true);
        Rest.FindFirst();
        ProdOrder.Get(Original."Prod. Order Status", Original."Prod. Order No.");
        FirstQty := Round(ProdOrder.Quantity * Original."Quantity Share", 1);
        RestQty := ProdOrder.Quantity - FirstQty;
        if (FirstQty <= 0) or (RestQty <= 0) then
            Error(SplitErr, ProdOrder."No.", ProdOrder.Quantity);

        ProdOrder.Validate(Quantity, FirstQty);
        ProdOrder.Modify(true);
        Commit();
        Refresh(ProdOrder);
        ProdOrder.Get(ProdOrder.Status, ProdOrder."No.");
        Handled(Original, StrSubstNo(ShortenedTxt, FirstQty, ProdOrder."Ending Date-Time"));

        NewOrder.Init();
        NewOrder.Status := ProdOrder.Status;
        NewOrder."No." := '';
        NewOrder.Insert(true);
        NewOrder.Validate("Source Type", NewOrder."Source Type"::Item);
        NewOrder.Validate("Source No.", ProdOrder."Source No.");
        NewOrder.Validate("Location Code", ProdOrder."Location Code");
        NewOrder.Validate(Quantity, RestQty);
        NewOrder.Validate("Starting Time", DT2Time(Rest."New Starting Date-Time"));
        NewOrder.Validate("Starting Date", DT2Date(Rest."New Starting Date-Time"));
        NewOrder.Modify(true);
        Commit();
        Refresh(NewOrder);
        NewOrder.Get(NewOrder.Status, NewOrder."No.");
        Rest."Prod. Order No." := NewOrder."No.";
        Handled(Rest, StrSubstNo(CreatedTxt, NewOrder."No.", RestQty, NewOrder."Starting Date-Time", NewOrder."Ending Date-Time"));
    end;

    local procedure Refresh(var ProdOrder: Record "Production Order")
    var
        ToRefresh: Record "Production Order";
        RefreshProdOrder: Report "Refresh Production Order";
    begin
        ToRefresh.Get(ProdOrder.Status, ProdOrder."No.");
        ToRefresh.SetRecFilter();
        RefreshProdOrder.SetTableView(ToRefresh);
        RefreshProdOrder.InitializeRequest(0, true, true, true, false);
        RefreshProdOrder.UseRequestPage(false);
        RefreshProdOrder.RunModal();
    end;

    local procedure Handled(var Row: Record "EOPS Move Suggestion"; ResultText: Text)
    begin
        Row.Status := Row.Status::Accepted;
        Row."Handled By" := CopyStr(UserId(), 1, MaxStrLen(Row."Handled By"));
        Row."Handled At" := CurrentDateTime();
        Row.Result := CopyStr(ResultText, 1, MaxStrLen(Row.Result));
        Row.Modify();
    end;

    local procedure MoveOrder(var Row: Record "EOPS Move Suggestion")
    var
        ProdOrder: Record "Production Order";
    begin
        ProdOrder.Get(Row."Prod. Order Status", Row."Prod. Order No.");
        ProdOrder.Validate("Starting Time", DT2Time(Row."New Starting Date-Time"));
        ProdOrder.Validate("Starting Date", DT2Date(Row."New Starting Date-Time"));
        ProdOrder.Modify(true);
        Commit();
        Refresh(ProdOrder);
        ProdOrder.Get(Row."Prod. Order Status", Row."Prod. Order No.");
        Handled(Row, StrSubstNo(ResultTxt, ProdOrder."Starting Date-Time", ProdOrder."Ending Date-Time"));
    end;

    procedure Reject(var Suggestion: Record "EOPS Move Suggestion")
    var
        Rows: Record "EOPS Move Suggestion";
    begin
        SameSuggestion(Suggestion, Rows);
        Rows.ModifyAll("Handled By", CopyStr(UserId(), 1, MaxStrLen(Rows."Handled By")));
        Rows.ModifyAll("Handled At", CurrentDateTime());
        Rows.ModifyAll(Status, Rows.Status::Rejected);
        Suggestion.Get(Suggestion."Entry No.");
    end;

    // The open rows of the suggestion the row belongs to (one for a move, two for a swap).
    local procedure SameSuggestion(Suggestion: Record "EOPS Move Suggestion"; var Rows: Record "EOPS Move Suggestion")
    begin
        if Suggestion.Status <> Suggestion.Status::Open then
            Error(NotOpenErr);
        Rows.SetRange("Suggestion No.", Suggestion."Suggestion No.");
        Rows.SetRange("Fetched At", Suggestion."Fetched At");
        Rows.SetRange(Status, Rows.Status::Open);
    end;

    // ---------------- The payload: the same names as the API pages and lib/bc.js ----------------

    procedure BuildPayload(Setup: Record "EOPS Planning Setup") Payload: JsonObject
    begin
        Payload.Add('version', 1);
        Payload.Add('firma', CompanyName());
        Payload.Add('items', Items());
        Payload.Add('itemPlanning', ItemPlanning());
        Payload.Add('salesLines', SalesLines());
        Payload.Add('purchaseLines', PurchaseLines());
        Payload.Add('vendors', Vendors());
        Payload.Add('routingLines', RoutingLines());
        Payload.Add('productionBomLines', BomLines());
        Payload.Add('workCenters', WorkCenters());
        Payload.Add('productionOrders', ProductionOrders());
        Payload.Add('prodOrderRoutingLines', ProdOrderRoutingLines());
        Payload.Add('capacityEntries', CapacityEntries());
        Payload.Add('meterReadings', MeterReadings());
        Payload.Add('indstillinger', Settings(Setup));
    end;

    local procedure Items() Result: JsonArray
    var
        Item: Record Item;
        O: JsonObject;
    begin
        Item.SetLoadFields("No.", Description, Type, "Unit Cost", "Base Unit of Measure");
        if Item.FindSet() then
            repeat
                Item.CalcFields(Inventory);
                Clear(O);
                O.Add('number', Item."No.");
                O.Add('displayName', Item.Description);
                O.Add('type', EnumName(Item.Type.Names(), Item.Type.Ordinals(), Item.Type.AsInteger()));
                O.Add('inventory', Item.Inventory);
                O.Add('unitCost', Item."Unit Cost");
                O.Add('baseUnitOfMeasureCode', Item."Base Unit of Measure");
                Result.Add(O);
            until Item.Next() = 0;
    end;

    local procedure ItemPlanning() Result: JsonArray
    var
        Item: Record Item;
        O: JsonObject;
    begin
        Item.SetLoadFields("No.", Description, "Replenishment System", "Production BOM No.", "Routing No.", "Safety Stock Quantity", "Lead Time Calculation", "Minimum Order Quantity", "Vendor No.");
        if Item.FindSet() then
            repeat
                Clear(O);
                O.Add('number', Item."No.");
                O.Add('displayName', Item.Description);
                O.Add('replenishmentSystem', EnumName(Item."Replenishment System".Names(), Item."Replenishment System".Ordinals(), Item."Replenishment System".AsInteger()));
                O.Add('productionBomNumber', Item."Production BOM No.");
                O.Add('routingNumber', Item."Routing No.");
                O.Add('safetyStockQuantity', Item."Safety Stock Quantity");
                O.Add('leadTimeCalculation', Format(Item."Lead Time Calculation", 0, 9));
                O.Add('minimumOrderQuantity', Item."Minimum Order Quantity");
                O.Add('vendorNumber', Item."Vendor No.");
                Result.Add(O);
            until Item.Next() = 0;
    end;

    local procedure SalesLines() Result: JsonArray
    var
        SalesLine: Record "Sales Line";
        SalesHeader: Record "Sales Header";
        O: JsonObject;
    begin
        SalesLine.SetRange("Document Type", SalesLine."Document Type"::Order);
        SalesLine.SetRange(Type, SalesLine.Type::Item);
        SalesLine.SetFilter("Outstanding Quantity", '>0');
        if SalesLine.FindSet() then
            repeat
                if SalesHeader."No." <> SalesLine."Document No." then
                    if not SalesHeader.Get(SalesLine."Document Type", SalesLine."Document No.") then
                        Clear(SalesHeader);
                Clear(O);
                O.Add('orderNumber', SalesLine."Document No.");
                O.Add('customer', SalesHeader."Sell-to Customer Name");
                O.Add('itemNumber', SalesLine."No.");
                O.Add('outstanding', SalesLine."Outstanding Quantity");
                O.Add('shipmentDate', Format(SalesLine."Shipment Date", 0, 9));
                O.Add('orderDate', Format(SalesHeader."Order Date", 0, 9));
                Result.Add(O);
            until SalesLine.Next() = 0;
    end;

    local procedure PurchaseLines() Result: JsonArray
    var
        PurchaseLine: Record "Purchase Line";
        O: JsonObject;
    begin
        PurchaseLine.SetRange("Document Type", PurchaseLine."Document Type"::Order);
        PurchaseLine.SetRange(Type, PurchaseLine.Type::Item);
        PurchaseLine.SetFilter("Outstanding Quantity", '>0');
        if PurchaseLine.FindSet() then
            repeat
                Clear(O);
                O.Add('orderNumber', PurchaseLine."Document No.");
                O.Add('vendorNumber', PurchaseLine."Buy-from Vendor No.");
                O.Add('itemNumber', PurchaseLine."No.");
                O.Add('outstanding', PurchaseLine."Outstanding Quantity");
                O.Add('expectedReceiptDate', Format(PurchaseLine."Expected Receipt Date", 0, 9));
                Result.Add(O);
            until PurchaseLine.Next() = 0;
    end;

    local procedure Vendors() Result: JsonArray
    var
        Vendor: Record Vendor;
        O: JsonObject;
    begin
        Vendor.SetLoadFields("No.", Name);
        if Vendor.FindSet() then
            repeat
                Clear(O);
                O.Add('number', Vendor."No.");
                O.Add('displayName', Vendor.Name);
                Result.Add(O);
            until Vendor.Next() = 0;
    end;

    local procedure RoutingLines() Result: JsonArray
    var
        RoutingLine: Record "Routing Line";
        O: JsonObject;
    begin
        if RoutingLine.FindSet() then
            repeat
                Clear(O);
                O.Add('routingNumber', RoutingLine."Routing No.");
                O.Add('versionCode', RoutingLine."Version Code");
                O.Add('operationNumber', RoutingLine."Operation No.");
                O.Add('type', EnumName(RoutingLine.Type.Names(), RoutingLine.Type.Ordinals(), RoutingLine.Type.AsInteger()));
                O.Add('number', RoutingLine."No.");
                O.Add('workCenterNumber', RoutingLine."Work Center No.");
                O.Add('setupTime', RoutingLine."Setup Time");
                O.Add('setupTimeUnitOfMeasureCode', RoutingLine."Setup Time Unit of Meas. Code");
                O.Add('runTime', RoutingLine."Run Time");
                O.Add('runTimeUnitOfMeasureCode', RoutingLine."Run Time Unit of Meas. Code");
                if RoutingLine."EOPS kWh per Unit" > 0 then
                    O.Add('kwhPerUnit', RoutingLine."EOPS kWh per Unit");
                if RoutingLine."EOPS Setup kWh" > 0 then
                    O.Add('setupKwh', RoutingLine."EOPS Setup kWh");
                Result.Add(O);
            until RoutingLine.Next() = 0;
    end;

    local procedure BomLines() Result: JsonArray
    var
        BomLine: Record "Production BOM Line";
        O: JsonObject;
    begin
        if BomLine.FindSet() then
            repeat
                Clear(O);
                O.Add('productionBomNumber', BomLine."Production BOM No.");
                O.Add('versionCode', BomLine."Version Code");
                O.Add('lineNumber', BomLine."Line No.");
                O.Add('type', EnumName(BomLine.Type.Names(), BomLine.Type.Ordinals(), BomLine.Type.AsInteger()));
                O.Add('number', BomLine."No.");
                O.Add('quantityPer', BomLine."Quantity per");
                O.Add('unitOfMeasureCode', BomLine."Unit of Measure Code");
                O.Add('scrapPercent', BomLine."Scrap %");
                Result.Add(O);
            until BomLine.Next() = 0;
    end;

    local procedure WorkCenters() Result: JsonArray
    var
        WorkCenter: Record "Work Center";
        O: JsonObject;
    begin
        if WorkCenter.FindSet() then
            repeat
                Clear(O);
                O.Add('number', WorkCenter."No.");
                O.Add('name', WorkCenter.Name);
                O.Add('capacity', WorkCenter.Capacity);
                O.Add('efficiency', WorkCenter.Efficiency);
                O.Add('unitOfMeasureCode', WorkCenter."Unit of Measure Code");
                O.Add('shopCalendarCode', WorkCenter."Shop Calendar Code");
                Result.Add(O);
            until WorkCenter.Next() = 0;
    end;

    local procedure ProductionOrders() Result: JsonArray
    var
        ProdOrder: Record "Production Order";
        O: JsonObject;
    begin
        ProdOrder.SetFilter(Status, '%1|%2|%3', ProdOrder.Status::Planned, ProdOrder.Status::"Firm Planned", ProdOrder.Status::Released);
        if ProdOrder.FindSet() then
            repeat
                Clear(O);
                O.Add('status', EnumName(ProdOrder.Status.Names(), ProdOrder.Status.Ordinals(), ProdOrder.Status.AsInteger()));
                O.Add('number', ProdOrder."No.");
                O.Add('description', ProdOrder.Description);
                O.Add('sourceType', EnumName(ProdOrder."Source Type".Names(), ProdOrder."Source Type".Ordinals(), ProdOrder."Source Type".AsInteger()));
                O.Add('sourceNumber', ProdOrder."Source No.");
                O.Add('quantity', ProdOrder.Quantity);
                O.Add('startingDateTime', Format(ProdOrder."Starting Date-Time", 0, 9));
                O.Add('endingDateTime', Format(ProdOrder."Ending Date-Time", 0, 9));
                O.Add('dueDate', Format(ProdOrder."Due Date", 0, 9));
                O.Add('routingNumber', ProdOrder."Routing No.");
                O.Add('locationCode', ProdOrder."Location Code");
                Result.Add(O);
            until ProdOrder.Next() = 0;
    end;

    local procedure ProdOrderRoutingLines() Result: JsonArray
    var
        RoutingLine: Record "Prod. Order Routing Line";
        O: JsonObject;
    begin
        RoutingLine.SetFilter(Status, '%1|%2|%3', RoutingLine.Status::Planned, RoutingLine.Status::"Firm Planned", RoutingLine.Status::Released);
        if RoutingLine.FindSet() then
            repeat
                Clear(O);
                O.Add('status', EnumName(RoutingLine.Status.Names(), RoutingLine.Status.Ordinals(), RoutingLine.Status.AsInteger()));
                O.Add('prodOrderNumber', RoutingLine."Prod. Order No.");
                O.Add('routingReferenceNumber', RoutingLine."Routing Reference No.");
                O.Add('operationNumber', RoutingLine."Operation No.");
                O.Add('type', EnumName(RoutingLine.Type.Names(), RoutingLine.Type.Ordinals(), RoutingLine.Type.AsInteger()));
                O.Add('number', RoutingLine."No.");
                O.Add('workCenterNumber', RoutingLine."Work Center No.");
                O.Add('startingDateTime', Format(RoutingLine."Starting Date-Time", 0, 9));
                O.Add('endingDateTime', Format(RoutingLine."Ending Date-Time", 0, 9));
                O.Add('setupTime', RoutingLine."Setup Time");
                O.Add('runTime', RoutingLine."Run Time");
                Result.Add(O);
            until RoutingLine.Next() = 0;
    end;

    // What was actually run the last 30 days, so the service can learn each line's real power from the meter.
    local procedure CapacityEntries() Result: JsonArray
    var
        Entry: Record "Capacity Ledger Entry";
        O: JsonObject;
    begin
        Entry.SetFilter("Posting Date", '>=%1', CalcDate('<-30D>', Today()));
        Entry.SetFilter("Work Center No.", '<>%1', '');
        Entry.SetLoadFields("Posting Date", "Work Center No.", "Item No.", "Starting Time", "Ending Time", "Output Quantity", "Run Time");
        if Entry.FindSet() then
            repeat
                Clear(O);
                O.Add('workCenterNumber', Entry."Work Center No.");
                O.Add('itemNumber', Entry."Item No.");
                O.Add('postingDate', Format(Entry."Posting Date", 0, 9));
                O.Add('startingTime', Format(Entry."Starting Time", 0, 9));
                O.Add('endingTime', Format(Entry."Ending Time", 0, 9));
                O.Add('outputQuantity', Entry."Output Quantity");
                O.Add('runTime', Entry."Run Time");
                Result.Add(O);
            until Entry.Next() = 0;
    end;

    // The settings in the shape of fabrik.json (lib/fabrikfraerp.js): only what the planner has filled in.
    // The meter readings imported in the last 35 days (outside Denmark, where the server has no Eloverblik), so the
    // service learns each work center's real power from what was run.
    local procedure MeterReadings() Result: JsonArray
    var
        Reading: Record "EOPS Meter Reading";
        O: JsonObject;
    begin
        Reading.SetFilter("Reading Time", '>=%1', CreateDateTime(CalcDate('<-35D>', Today()), 0T));
        if Reading.FindSet() then
            repeat
                Clear(O);
                O.Add('time', Format(Reading."Reading Time", 0, 9));
                O.Add('kwh', Reading.kWh);
                Result.Add(O);
            until Reading.Next() = 0;
    end;

    local procedure Settings(Setup: Record "EOPS Planning Setup") Result: JsonObject
    var
        WorkCenter: Record "Work Center";
        Shift: JsonObject;
        Hours: JsonArray;
        Wage: JsonObject;
        Storage: JsonObject;
        Price: JsonObject;
        Lines: JsonObject;
        Line: JsonObject;
    begin
        Result.Add('navn', CompanyName());
        Hours.Add(Setup."Shift Start Hour");
        Hours.Add(Setup."Shift End Hour");
        Shift.Add('hverdage', Hours);
        Shift.Add('weekend', Setup."Weekend Staffed");
        Result.Add('skift', Shift);
        if Setup."Hourly Wage" > 0 then begin
            Wage.Add('timeloen', Setup."Hourly Wage");
            Wage.Add('tillaeg', Setup."Overtime Premium %" / 100);
            Result.Add('loen', Wage);
        end;
        if Setup."Pallet Places" > 0 then begin
            Storage.Add('pallepladser', Setup."Pallet Places");
            Result.Add('lager', Storage);
        end;
        Result.Add('afsendelse_kl', Setup."Ship Hour");
        if Setup."Crew per Hour" > 0 then
            Result.Add('mandskab', Setup."Crew per Hour");
        if Setup."Price Agreement" = Setup."Price Agreement"::Fixed then begin
            Price.Add('type', 'fast');
            Price.Add('kr_pr_kwh', Setup."Fixed Price per kWh");
        end else
            Price.Add('type', 'spot');
        Result.Add('prisaftale', Price);
        if Setup.Priority = Setup.Priority::Price then
            Result.Add('prioritet', 'pris')
        else
            Result.Add('prioritet', 'co2');
        Result.Add('omraade', EnumName(Setup."Price Area".Names(), Setup."Price Area".Ordinals(), Setup."Price Area".AsInteger()));
        AddCurrency(Result);
        if Setup."Own Grid Tariff" then
            Result.Add('egen_tarif', OwnTariff(Setup));
        if Setup.Address <> '' then
            Result.Add('adresse', Setup.Address);
        Result.Add('tarifniveau', Setup."Tariff Level");
        Result.Add('maks', Setup."Max Suggestions");
        Result.Add('vindue_timer', Setup."Window Hours");
        if WorkCenter.FindSet() then
            repeat
                if (WorkCenter."EOPS Running kW" > 0) or (WorkCenter."EOPS Base kW" > 0) or (WorkCenter."EOPS Operators" > 0) or (WorkCenter."EOPS Min. Run Hours" > 0) or (WorkCenter."EOPS Min. Rest Hours" > 0) then begin
                    Clear(Line);
                    if WorkCenter."EOPS Running kW" > 0 then
                        Line.Add('kw_i_drift', WorkCenter."EOPS Running kW");
                    if WorkCenter."EOPS Base kW" > 0 then
                        Line.Add('grund_kw', WorkCenter."EOPS Base kW");
                    if WorkCenter."EOPS Operators" > 0 then
                        Line.Add('operatoerer', WorkCenter."EOPS Operators");
                    if WorkCenter."EOPS Min. Run Hours" > 0 then
                        Line.Add('min_drift_timer', WorkCenter."EOPS Min. Run Hours");
                    if WorkCenter."EOPS Min. Rest Hours" > 0 then
                        Line.Add('min_hvile_timer', WorkCenter."EOPS Min. Rest Hours");
                    Lines.Add(WorkCenter."No.", Line);
                end;
            until WorkCenter.Next() = 0;
        Result.Add('linjer', Lines);
    end;

    // The company's currency (LCY), and how many LCY one EUR is from BC's own exchange rates when it has one. Without
    // a rate the server uses the ECB's.
    local procedure AddCurrency(var Result: JsonObject)
    var
        GLSetup: Record "General Ledger Setup";
        Currency: Record Currency;
        ExchangeRate: Record "Currency Exchange Rate";
        Factor: Decimal;
    begin
        if not GLSetup.Get() then
            exit;
        if GLSetup."LCY Code" = '' then
            exit;
        Result.Add('valuta', GLSetup."LCY Code");
        if (GLSetup."LCY Code" = 'EUR') or not Currency.Get('EUR') then
            exit;
        Factor := ExchangeRate.ExchangeRate(Today(), 'EUR');
        if Factor > 0 then
            Result.Add('eur_kurs', Round(1 / Factor, 0.000001));
    end;

    // The own grid tariff as the server reads it: { grundpris, perioder: [{ fra_kl, til_kl, tillaeg, hverdage, maaneder }] }.
    local procedure OwnTariff(Setup: Record "EOPS Planning Setup") Result: JsonObject
    var
        Period: Record "EOPS Grid Tariff Period";
        Periods: JsonArray;
        P: JsonObject;
        Months: JsonArray;
        Month: Integer;
    begin
        Result.Add('grundpris', Setup."Grid Tariff Base per kWh");
        if Period.FindSet() then
            repeat
                Clear(P);
                Clear(Months);
                P.Add('fra_kl', Period."From Hour");
                P.Add('til_kl', Period."To Hour");
                P.Add('tillaeg', Period."Surcharge per kWh");
                P.Add('hverdage', Period."Weekdays Only");
                if (Period."From Month" > 0) and (Period."To Month" > 0) then begin
                    Month := Period."From Month";
                    Months.Add(Month);
                    while Month <> Period."To Month" do begin
                        Month := Month mod 12 + 1;
                        Months.Add(Month);
                    end;
                    P.Add('maaneder', Months);
                end;
                Periods.Add(P);
            until Period.Next() = 0;
        Result.Add('perioder', Periods);
    end;

    // ---------------- Helpers ----------------

    // The enum value's name (language independent, as the API pages give it), not its translated caption.
    local procedure EnumName(Names: List of [Text]; Ordinals: List of [Integer]; Value: Integer): Text
    var
        Index: Integer;
    begin
        Index := Ordinals.IndexOf(Value);
        if Index = 0 then
            exit(Format(Value));
        exit(Names.Get(Index));
    end;

    local procedure StatusFromName(Name: Text) Status: Enum "Production Order Status"
    var
        Index: Integer;
    begin
        Index := Status.Names().IndexOf(Name);
        if Index = 0 then
            exit(Status::Released);
        Status := Enum::"Production Order Status".FromInteger(Status.Ordinals().Get(Index));
    end;

    local procedure GetText(O: JsonObject; Name: Text): Text
    var
        Token: JsonToken;
    begin
        if O.Get(Name, Token) then
            if Token.IsValue() then
                if not Token.AsValue().IsNull() then
                    exit(Token.AsValue().AsText());
        exit('');
    end;

    local procedure GetInteger(O: JsonObject; Name: Text): Integer
    var
        Token: JsonToken;
    begin
        if O.Get(Name, Token) then
            if Token.IsValue() then
                if not Token.AsValue().IsNull() then
                    exit(Token.AsValue().AsInteger());
        exit(0);
    end;

    local procedure GetBoolean(O: JsonObject; Name: Text): Boolean
    var
        Token: JsonToken;
    begin
        if O.Get(Name, Token) then
            if Token.IsValue() then
                if not Token.AsValue().IsNull() then
                    exit(Token.AsValue().AsBoolean());
        exit(false);
    end;

    local procedure GetDateTime(O: JsonObject; Name: Text): DateTime
    var
        Token: JsonToken;
    begin
        if O.Get(Name, Token) then
            if Token.IsValue() then
                if not Token.AsValue().IsNull() then
                    exit(Token.AsValue().AsDateTime());
        exit(0DT);
    end;

    // A number, optionally inside a nested object (Inner = '' for none).
    local procedure GetDecimal(O: JsonObject; Name: Text; Inner: Text): Decimal
    var
        Token: JsonToken;
    begin
        if not O.Get(Name, Token) then
            exit(0);
        if Inner <> '' then begin
            if not Token.IsObject() then
                exit(0);
            if not Token.AsObject().Get(Inner, Token) then
                exit(0);
        end;
        if Token.IsValue() then
            if not Token.AsValue().IsNull() then
                exit(Token.AsValue().AsDecimal());
        exit(0);
    end;
}
