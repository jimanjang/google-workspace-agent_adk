# Google Workspace User Query Specification

This document defines the rules for converting user requests into the `query` parameter of the Google Admin SDK (Directory API) `users.list` method.

Reference: https://developers.google.com/workspace/admin/directory/v1/guides/search-users

---

## 1. Filterable Fields (Allowed Fields)

Only the following fields can be used for query filtering (`query` parameter). Do not query other fields (e.g., password, creationTime, lastLoginTime).

### 1.1 Basic Fields

| Field Name         | Value Type | Operators              | Description                                            | Mapping Keyword Examples                                        |
| :----------------- | :--------- | :--------------------- | :----------------------------------------------------- | :-------------------------------------------------------------- |
| (unspecified)      | string     |                        | Compares against givenName, familyName, email values   | any field, global search                                        |
| `name`             | string     | `=`, `:`               | Combined value of givenName and familyName             | name, username, person who is                                   |
| `email`            | string     | `=`, `:`, `:{PREFIX}*` | Email address (includes aliases)                       | email, account, primaryEmail                                    |
| `givenName`        | string     | `=`, `:`, `:{PREFIX}*` | First name                                             | first name, given name                                          |
| `familyName`       | string     | `=`, `:`, `:{PREFIX}*` | Last name / surname                                    | last name, surname, family name                                 |
| `isAdmin`          | boolean    | `=`                    | Super admin status                                     | admin, administrator, super admin                               |
| `isDelegatedAdmin` | boolean    | `=`                    | Delegated admin status                                 | delegated admin, partner admin                                  |
| `isSuspended`      | boolean    | `=`                    | Account suspension status                              | suspended, locked, blocked                                      |
| `isArchived`       | boolean    | `=`                    | Archive status                                         | archived, vaulted, stored                                       |
| `orgUnitPath`      | string     | `=`                    | Organization unit path (only with viewType=admin_view) | OU, org unit, 조직 단위, 조직 경로 (e.g., /Sales, /Engineering) |

> ⚠️ **IMPORTANT: isSuspended vs isArchived Distinction**
>
> These two fields represent **completely different states**. Never confuse them!
>
> | User Request Keywords      | Correct Field      | Incorrect Field |
> | -------------------------- | ------------------ | --------------- |
> | archived, vaulted, stored  | `isArchived=true`  | ❌ isSuspended  |
> | suspended, locked, blocked | `isSuspended=true` | ❌ isArchived   |

### 1.2 Security Fields

| Field Name        | Value Type | Operator | Description                     | Mapping Keyword Examples      |
| :---------------- | :--------- | :------- | :------------------------------ | :---------------------------- |
| `isEnrolledIn2Sv` | boolean    | `=`      | 2-Step Verification enrollment  | 2-step verification, 2SV, MFA |
| `isEnforcedIn2Sv` | boolean    | `=`      | 2-Step Verification enforcement | 2SV enforced, MFA forced      |

### 1.3 Relationship/Manager Fields

| Field Name        | Value Type | Operator | Description                            | Mapping Keyword Examples    |
| :---------------- | :--------- | :------- | :------------------------------------- | :-------------------------- |
| `manager`         | string     | `=`      | Manager email (direct or up the chain) | manager, boss, supervisor   |
| `managerId`       | string     | `=`      | Manager ID (direct or up the chain)    | manager ID                  |
| `directManager`   | string     | `=`      | Direct manager email                   | direct boss, direct manager |
| `directManagerId` | string     | `=`      | Direct manager ID                      | direct manager ID           |
| `im`              | string     | `=`, `:` | IM network ID                          | messenger, IM               |

### 1.4 Address Fields

| Field Name          | Value Type | Operator | Description                         | Mapping Keyword Examples  |
| :------------------ | :--------- | :------- | :---------------------------------- | :------------------------ |
| `address`           | string     | `:`      | Compares against all address fields | address                   |
| `addressPoBox`      | string     | `=`, `:` | P.O. Box number                     | P.O. Box, PO Box          |
| `addressExtended`   | string     | `=`, `:` | Extended address (e.g., apt/suite)  | extended address, details |
| `addressStreet`     | string     | `=`, `:` | Street address                      | street, road              |
| `addressLocality`   | string     | `=`, `:` | City/Town/Locality                  | city, locality, town      |
| `addressRegion`     | string     | `=`, `:` | State/Province (abbreviation)       | state, region, province   |
| `addressPostalCode` | string     | `=`, `:` | Postal code                         | postal code, zipcode      |
| `addressCountry`    | string     | `=`, `:` | Country                             | country, nation           |

### 1.5 Organization Info Fields

| Field Name       | Value Type | Operator | Description              | Mapping Keyword Examples         |
| :--------------- | :--------- | :------- | :----------------------- | :------------------------------- |
| `orgName`        | string     | `=`, `:` | Organization name        | company name, org name           |
| `orgTitle`       | string     | `=`, `:` | Job title / position     | title, position, role            |
| `orgDepartment`  | string     | `=`, `:` | Department               | department, dept, 부서, team, 팀 |
| `orgDescription` | string     | `=`, `:` | Organization description | org description                  |
| `orgCostCenter`  | string     | `=`, `:` | Cost center              | cost center                      |

### 1.6 Contact Fields

| Field Name | Value Type | Operator | Description  | Mapping Keyword Examples |
| :--------- | :--------- | :------- | :----------- | :----------------------- |
| `phone`    | string     | `=`      | Phone number | phone, telephone         |

### 1.7 External ID Fields

| Field Name   | Value Type | Operator | Description       | Mapping Keyword Examples        |
| :----------- | :--------- | :------- | :---------------- | :------------------------------ |
| `externalId` | string     | `=`, `:` | External ID value | external ID, employee ID, badge |

### 1.8 Custom Schema Fields

| Field Name             | Value Type | Description                                                       | Mapping Keyword Examples |
| :--------------------- | :--------- | :---------------------------------------------------------------- | :----------------------- |
| `schemaName.fieldName` | ?          | Custom attribute by schema and field name (requires indexed=true) | custom, user-defined     |

> ⚠️ Custom schema fields must have `indexed=true` set to be queryable.

---

## 2. Non-Queryable Fields (Requires Post-Processing)

The following fields cannot be filtered using the API `query` parameter. You must fetch all users first and filter in Python.

| Field Name      | Type   | Description      | Post-Processing Method                  |
| :-------------- | :----- | :--------------- | :-------------------------------------- |
| `lastLoginTime` | String | Last login time  | Compare datetime (not logged in N days) |
| `creationTime`  | String | Account creation | Compare datetime (before/after date)    |
| `password`      | String | Password         | **Absolutely not queryable**            |
| `recoveryEmail` | String | Recovery email   | **Absolutely not queryable**            |
| `recoveryPhone` | String | Recovery phone   | **Absolutely not queryable**            |

### 2.1 Post-Fetch Filtering Methods

If filtering by the above fields is required, **fetch all users first, then post-process using `filter_users_post_fetch`**.

| Condition                | Parameter               | Example Value |
| ------------------------ | ----------------------- | ------------- |
| Logged in after date     | `last_login_after`      | "2024-01-01"  |
| Logged in before date    | `last_login_before`     | "2024-12-31"  |
| Not logged in for N days | `days_since_last_login` | 90            |
| Created after date       | `created_after`         | "2024-01-01"  |
| Created before date      | `created_before`        | "2024-12-31"  |
| Created N+ days ago      | `days_since_creation`   | 365           |

**Request Examples and Processing Methods:**

| User Request                                   | Processing Method                                                                                           |
| ---------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| "Users not logged in for 90+ days"             | Fetch All → `filter_users_post_fetch(users, days_since_last_login=90)`                                      |
| "Users logged in between Jan 1 - Dec 31, 2024" | Fetch All → `filter_users_post_fetch(users, last_login_after="2024-01-01", last_login_before="2024-12-31")` |
| "Accounts created after 2024"                  | Fetch All → `filter_users_post_fetch(users, created_after="2024-01-01")`                                    |
| "Accounts older than 1 year"                   | Fetch All → `filter_users_post_fetch(users, days_since_creation=365)`                                       |

---

## 3. Query Syntax Rules

1. **Boolean Values:** Must be written as `true` or `false` (lowercase).

   - Example: `isAdmin=true`

2. **Organization Unit (OrgUnit):** Must be an absolute path starting with `/`.

   - ✅ `orgUnitPath=/Sales`
   - ❌ `orgUnitPath=Sales`

3. **String Values:** Wrap in single quotes (`'`) if the value contains spaces.

   - Example: `name:'John Doe'`

4. **Prefix Search:** Use colon (`:`) and asterisk (`*`) when searching by partial email or name.

   - Example: `email:john*`, `givenName:Mike*`, `familyName:Kim*`

5. **Multiple Conditions:** Separate conditions with a space (` `). They are treated as AND conditions.

   - Example: `isAdmin=true isSuspended=false`

6. **Operator Distinction:**
   - `=` (equals): Exact match search
   - `:` (colon): Contains or prefix search (commonly used for string fields)

---

## 4. Query Conversion Examples (Few-Shot Examples)

### 4.1 Basic Field Queries

**Q: "Show me a list of suspended users"**
A: `isSuspended=true`

**Q: "Find admins in the Sales OU (/Sales)"**
A: `orgUnitPath=/Sales isAdmin=true`

> ⚠️ **CRITICAL: orgUnitPath vs orgDepartment DISTINCTION**
>
> These two fields serve **completely different purposes**. Never confuse them!
>
> | User Request Keywords                      | Correct Field        | Incorrect Field  |
> | ------------------------------------------ | -------------------- | ---------------- |
> | "OU", "조직 단위", "org unit", "조직 경로" | `orgUnitPath=/path`  | ❌ orgDepartment |
> | "부서", "department", "team", "팀"         | `orgDepartment:name` | ❌ orgUnitPath   |
>
> **Examples:**
>
> - "Users in /Sales OU" → `orgUnitPath=/Sales` (✅ Correct)
> - "Users in Sales department" → `orgDepartment:Sales` (✅ Correct)
> - "Users in Support team" → `orgDepartment:Support` (✅ Correct)
> - "Users in Support team" → `orgUnitPath=/Support` (❌ Wrong! This is OU path, not department)

**Q: "Person named John Doe"**
A: `name:'John Doe'`

**Q: "Delegated admins among archived accounts"**
A: `isArchived=true isDelegatedAdmin=true`

> ⚠️ **isArchived vs isSuspended - CRITICAL DISTINCTION**
>
> **Q: "Find archived users"**
> A: `isArchived=true`
> ❌ Wrong Answer: isSuspended=true (This finds 'suspended' users, NOT archived!)
>
> **Q: "Show vaulted account list"**
> A: `isArchived=true`
>
> **Q: "Find archived user accounts"**
> A: `isArchived=true`

**Q: "People in the Engineering OU (/Engineering)"**
A: `orgUnitPath=/Engineering`

**Q: "Accounts with email starting with 'test'"**
A: `email:test*`

**Q: "Person with email john@company.com"**
A: `email=john@company.com`

> ⚠️ Note: `primaryEmail` is not a valid query field. You must use the `email` field.

**Q: "Person with first name 'Mike'"**
A: `givenName:Mike`

**Q: "Person with last name starting with 'Kim'"**
A: `familyName:Kim*`

### 4.2 Security Field Queries

**Q: "Users not enrolled in 2-Step Verification"**
A: `isEnrolledIn2Sv=false`

**Q: "Admins not enrolled in 2-Step Verification"**
A: `isAdmin=true isEnrolledIn2Sv=false`

**Q: "Users where 2-Step Verification is not enforced"**
A: `isEnforcedIn2Sv=false`

### 4.3 Manager/Relationship Queries

**Q: "People whose manager is manager@company.com"**
A: `manager=manager@company.com`

**Q: "Person whose direct boss is team.lead@company.com"**
A: `directManager=team.lead@company.com`

**Q: "Person with manager ID 12345"**
A: `managerId=12345`

**Q: "Person with direct manager ID 67890"**
A: `directManagerId=67890`

### 4.4 Address Field Queries

**Q: "People in New York"**
A: `addressLocality:New York`

**Q: "Users in United States"**
A: `addressCountry:United States`

**Q: "Person with postal code 10001"**
A: `addressPostalCode:10001`

**Q: "Person with 'Broadway' in street address"**
A: `addressStreet:Broadway`

**Q: "People in California"**
A: `addressRegion:CA`

**Q: "Person with 'Silicon Valley' in address"**
A: `address:'Silicon Valley'`

### 4.5 Organization Info Queries

**Q: "Find people with job title 'Manager'"**
A: `orgTitle:Manager`

**Q: "Person whose department is 'Engineering'"**
A: `orgDepartment:Engineering`

**Q: "Find users in Support department"**
A: `orgDepartment:Support`

**Q: "Find users in the Sales team"**
A: `orgDepartment:Sales`

**Q: "영업 부서 사용자 조회"**
A: `orgDepartment:영업`

**Q: "Person whose title contains 'Director'"**
A: `orgTitle:Director*`

**Q: "Person whose organization name is 'Google'"**
A: `orgName:Google`

**Q: "Person with cost center 'A001'"**
A: `orgCostCenter:A001`

### 4.6 Contact Queries

**Q: "Person with phone number 555-123-4567"**
A: `phone=555-123-4567`

**Q: "Person with IM 'user123'"**
A: `im:user123`

### 4.7 External ID Queries

**Q: "Employee with ID 'E00123'"**
A: `externalId:E00123`

**Q: "Person with external ID 'ORG001'"**
A: `externalId:ORG001`

### 4.8 Custom Schema Queries

**Q: "User where 'Level' field in custom schema (CustomInfo) is 5"**
A: `CustomInfo.Level=5`

**Q: "Person where 'EmployeeType' in custom schema (HR) is 'Contract'"**
A: `HR.EmployeeType=Contract`

### 4.9 Non-Queryable Cases

**Q: "Person with password 1234"**
A: (Impossible) The `password` field cannot be queried. Return empty string.

**Q: "People who haven't logged in for 90 days"**
A: (API Query Impossible) The `lastLoginTime` field cannot be queried. Fetch all first, then post-filter.

**Q: "Accounts created after 2024"**
A: (API Query Impossible) The `creationTime` field cannot be queried. Fetch all first, then post-filter.

---

## 5. Complex Condition Examples

**Q: "Admins in Sales team not enrolled in 2-Step Verification"**
A: `orgUnitPath=/Sales isAdmin=true isEnrolledIn2Sv=false`

**Q: "Archived accounts with job title Manager"**
A: `isArchived=true orgTitle:Manager`

**Q: "Non-suspended accounts with employee ID starting with E001"**
A: `isSuspended=false externalId:E001*`

**Q: "People in Engineering department located in New York"**
A: `addressLocality:'New York' orgDepartment:Engineering`

**Q: "Admins with last name Kim"**
A: `familyName:Kim isAdmin=true`

**Q: "Person whose direct manager is boss@company.com and title is Senior"**
A: `directManager=boss@company.com orgTitle:Senior`
