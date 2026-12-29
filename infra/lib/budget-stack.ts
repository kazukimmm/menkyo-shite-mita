import { Stack, type StackProps } from "aws-cdk-lib";
import * as budgets from "aws-cdk-lib/aws-budgets";
import type { Construct } from "constructs";

import type { InfraConfig } from "./config.js";

export interface BudgetStackProps extends StackProps {
  config: InfraConfig;
}

/** 月の予算と通知（実績が 80% を超えたとき・見込みが 100% を超えたとき）。設定が空なら作らない（bin/app.ts） */
export class BudgetStack extends Stack {
  constructor(scope: Construct, id: string, props: BudgetStackProps) {
    super(scope, id, props);
    const { config } = props;
    const subscribers = [{ subscriptionType: "EMAIL", address: config.budgetEmail }];
    new budgets.CfnBudget(this, "Monthly", {
      budget: {
        budgetName: `rehearsal-${config.environment}-monthly`,
        budgetType: "COST",
        timeUnit: "MONTHLY",
        budgetLimit: { amount: config.budgetMonthlyUsd, unit: "USD" },
      },
      notificationsWithSubscribers: [
        {
          notification: {
            notificationType: "ACTUAL",
            comparisonOperator: "GREATER_THAN",
            threshold: 80,
            thresholdType: "PERCENTAGE",
          },
          subscribers,
        },
        {
          notification: {
            notificationType: "FORECASTED",
            comparisonOperator: "GREATER_THAN",
            threshold: 100,
            thresholdType: "PERCENTAGE",
          },
          subscribers,
        },
      ],
    });
  }
}
